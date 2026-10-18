---
feature: vault-stage-conversion-ipc
status: product wiring (IPC entrance); 3 tests; verified end-to-end over real WS
updated: 2026-10-18
baseline: 未提交工作树
---

# `vault.stage_conversion`：用户终于点得到了

## 1. 起因：连续三轮"未做"的最后一条

§6.162/§6.163/§6.164 每一轮的"未做"里都有同一句话：**"没有 IPC/UI 入口——
用户还点不到。"** 能力本身已经三重验证过（暂存 → 启动时应用 → 转换后的库能跑真实
对话并重启），但**没有任何命令能触发它**。本轮把入口补上。

## 2. 做法：沿仓库既有模式，不发明新的

- `protocol/messages.py`：新增 `CommandType.VAULT_STAGE_CONVERSION = "vault.stage_conversion"`，
  **docstring 里写明为什么没有 "convert now"**（engine 存在但空闲时替换会成功、
  然后 engine 永远打不开——`create_engine` 建好时就定了明文/加密，不重看文件头）。
- `app.py`：在**既有**的 `backup_fns` 表里加 `"stage_conversion"`——与 create/list/
  verify/restore/inspect 同一张表、同一个注入点，**不另开一条通路**。
- `ipc/handlers/continuity.py`：新增 `vault_stage_conversion` 并注册进 `HANDLERS`
  （**不是**在 handle_command 里写 if 分支——`tests/test_ipc_dispatch.py` 会拦）。
- `scripts/generate_protocol.py` 重新生成 schema/TS/fixtures。

**处理函数的两条关键行为**（都是 shell 真正依赖的）：

1. **未确认 → `confirmation_required` 这个**专门的**错误码**。
   不是通用 error——shell 必须能分清"**需要一个决定**"和"**失败了**"，
   否则 UI 只会显示失败，用户永远学不到那句话
   （convenience 模式钥匙来自本机账户，转换后的文件**不需要用户知道的密码就能打开**）。
2. **拒绝时不写标记**——否则它会在以后每次启动都开火。

## 3. 端到端实测（真实 Core + 真实 WS）

```text
[1] db created: PLAINTEXT  marker=False
[2] unconfirmed: type=error payload={"code": "confirmation_required", "message":
      "a convenience-mode vault derives its key fro...
    marker after: False
[3] confirmed  : type=vault.conversion payload={"staged": true, "restart_required": true}
    marker after: True
[4] after keyed boot: db=ENCRYPTED marker=False
[5] restage on encrypted: {"staged": false, "error": "database is already encrypted"}
IPC_STAGE_CONVERSION_OK
```

**第 4 步是闭环**：IPC 暂存的标记，**正是启动路径消费的那个**——
同一次重启把库转成密文并消费标记。第 5 步证明**幂等**（已加密时再暂存会被拒）。

## 4. 测试两次踩坑，都记下了

**①假 context 藏不住接线 bug**：第一版用一个手写的 `_Ctx` stub，
**没有 `token` 属性**，认证直接挂——**这恰恰说明 stub 会掩盖接线问题**，
于是改用**真 `CoreContext`**（镜像 `test_vault_rekey_ipc.py` 的构造）。

**②fixture 缺前置条件，测的是错的拒绝**：fixture 只建了目录没建库，
于是 `stage_conversion` 先撞上"**no database to convert**"——
**测试想断言确认路径，实际走的是缺库路径**。改 fixture 真建一个库，
并在注释里写明这个错误。

最终 3 项：**命令已注册**（有 handler，不是孤儿命令）、
**未确认 → 专门错误码 + 无标记**、**已确认 → `staged/restart_required` + 标记存在**。

## 5. 变异验证 2/2 全杀

```text
MUT1 返回通用错误而非 confirmation_required -> killed by [unconfirmed_refused]
MUT2 把 handler 从 HANDLERS 里删掉          -> killed by 全部 3 项
```

## 6. 未做与边界（重要）

- **UI 面还没有**：命令可达了，但壳里**没有按钮**、没有把
  "convenience 模式加密挡不住有决心的本机攻击者"这句话**写给用户看**。
  `VaultPanel.vue` 加一个入口是下一步（shell 侧，属于另一片）。
- **没有真机点过按钮**：验证到"真实 WS 命令 → 真实标记 → 真实转换"，
  **没有用真实壳点击流程走一遍**（那需要 Tauri 环境）。
- **restage 已加密库返回 `staged: false` 而非错误**：这是**幂等拒绝**，
  shell 如何呈现它（提示"已加密" vs 静默）**没有产品化**。
- **命令没有测试**"engine 存在时拒绝转换"——因为**根本没有那个路径**：
  命令只暂存，不转换。这是设计使然，不是缺口。
- 前几轮开放项不变：convenience 语义边界没产品化；回滚归档无上限/轮转；
  **"转换中途断电"序列仍无覆盖**；多轮长对话/FTS 命中/大表加密性能未测；
  `SORA_DB_KEY` 与 vault **优先级**、`public_export` 未接线、`keep_days` 未接 IPC、
  真 QQ 凭据验收未做、Windows Hello 未做、跨机恢复需第二台机器。
