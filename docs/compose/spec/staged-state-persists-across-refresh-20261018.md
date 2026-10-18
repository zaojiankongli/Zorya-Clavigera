---
feature: staged-state-persists-across-refresh
status: product fix (Core payload + shell); 4 tests + e2e; bug caught by e2e
updated: 2026-10-18
baseline: 未提交工作树
---

# "已暂存"要来自 Core，而不是组件的记忆

## 1. 起因：上一片自己写下的边界

§6.166 的"未做"里写着：**"暂存状态没有持久化到 UI：`staged` 是组件内存里的 ref，
面板刷新/重开就回到按钮。Core 端标记还在（幂等拒绝兜底），但 UI 不知道'已经暂存过'。"**

这个边界的实际危害：用户点了"下次启动时加密数据库"，**任何一次面板刷新都会把按钮
变回来**——最坏的情况是**重复暂存**（Core 幂等拒绝兜底，不至于出错，但 UI 在说谎）。

## 2. 做法：让双方读同一份事实

**Core 侧**（`backup.py` + `continuity.py`）：
- 新增 `conversion_pending(paths)`：读 `pending-conversion.json` 是否存在——
  **就是启动路径消费的那个文件**，所以 UI 和启动路径**不可能对"是否已暂存"产生分歧**。
- `VAULT_STATUS` 的 payload 里带上 `conversion_pending`（`asyncio.to_thread` 读文件，
  不阻塞事件循环；`ctx.paths` 为 None 时省略——不猜）。

**Shell 侧**（`VaultPanel.vue`）：
- `VaultStatus` 类型加上 `conversion_pending`；
- **删掉本地 `staged` ref**，模板改读 `status.conversion_pending`；
- 暂存成功后**主动 `refresh()`**，让状态行**来自磁盘上的标记**而不是"假设发送成功"。

## 3. e2e 抓了一个真 bug——而单测抓不到

第一版改完，**单测 4/4 绿、shell_build 绿**，**e2e 却红了**：
`vault-convert-staged` 一直不出现。逐步诊断：

```text
① 真 Core 实测:stage 后 vault.status 的 keys 里就有 conversion_pending=True
   -> Core 侧没问题
② 读 shell 代码 -> refresh() 第 39 行: if (!props.authed || busy.value) return;
   而暂存处理函数里 busy.value = true 之后才 await refresh()
   -> refresh 因为 busy 被自己的调用者占着而**静默返回**，状态从未刷新
```

**修法**：先 `busy.value = false` 再 `refresh()`，并在注释里写明为什么顺序重要。
重跑 **e2e 11 步全绿**。

**为什么单测抓不到**：单测验证的是"**Core 会报告什么**"——
而 bug 在"**shell 在什么时机去问**"。跨进程的时序问题只有
真浏览器 e2e 能看到；这也是仓库坚持"真 Core + 真 WS + 真浏览器"e2e 的原因。

## 4. 诊断时我自己的探针也错了两次

①探针猜 `fake.api_base` 属性名 → `AttributeError`（改成读真实的 `rest_base/token_base`）；
②最小复现上下文**缺 runs/conversations** → 适配器报 `core_unavailable`
（**假问题**：是我没搭好前置，不是产品坏了）。
**两次都是先证伪自己的探针，再继续。**

## 5. 验证

- **单测 4 项**（`test_vault_stage_conversion_ipc.py`，含新增的
  `test_the_status_reports_whether_a_conversion_is_staged`：
  stage 前 `conversion_pending is False`、stage 后 `is True` 且标记在盘上）。
  期间**又修了一处测试前置**：上下文没有 `vault_service` 时 `VAULT_STATUS`
  返回 `unavailable`，测试读到的是错误 payload 而不是状态——补上真 Vault。
- **变异 2/2 全杀**（删掉 payload 字段／报反值，均由新测试杀死）。
- **e2e 11 步全绿**，`SHELL_BUILD_OK`。

## 6. 未做与边界（重要）

- **暂存状态的可见性仍依赖 `db_encrypted === false`**：如果转换在下次启动
  **成功**了，面板会切到"已加密"行——但如果**失败**了（例如磁盘满），
  标记仍会保留（`apply_pending_conversion` 只在成功后消费标记？——不，
  当前实现在异常时也会消费标记并返回 error），**失败后按钮会回来**，
  但**没有一条"上次转换失败"的提示**。
- **`window.confirm` 依旧是最朴素的交互**（三句话挤一个原生弹窗）。
- **没有 Tauri 桌面壳里的人工点击**。
- **"转换中途断电"序列仍无覆盖**；回滚归档无上限/轮转。
- 既有开放项不变。
