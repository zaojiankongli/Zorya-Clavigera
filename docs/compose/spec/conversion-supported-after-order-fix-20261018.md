---
feature: conversion-supported-report-after-order-fix
status: regression I introduced is fixed; 4 tests; mutations 2/2 killed; e2e covers the working path
updated: 2026-10-18
baseline: 未提交工作树
---

# 我修好了功能，却让 UI 继续声称它不可用

## 1. 上一轮的修复留下了一个我自己造成的回归

§6.178 把顺序修好：**便利保险库现在能在启动阶段提供密钥**，
于是"暂存 → 下次启动写入"这条链**真的能用了**（启动矩阵第 3 例实测：只靠保险库就写入）。

但 §6.171（更早）给面板加的开关**没有跟着改**：

```python
payload["conversion_supported"] = bool(_os.environ.get("SORA_DB_KEY"))
```

**它的含义是"这次暂存能不能在下次启动跑成"**，而它只认环境变量。
于是**便利保险库的安装——恰恰是本轮修复让它能用的那批安装——
面板会把按钮藏起来**，理由是"做不到"。**功能可用，界面却说不可用。**

**这正是"修好一个地方、让它说的和做的对不上"这一类缺陷**，
和 §6.171/§6.173/§6.177 反复修过的"提示与实际不符"同源，只是方向相反。

## 2. 修法：把问题问对

真正要问的是**"下次启动时会不会有钥匙"**，答案有两类来源：

- `SORA_DB_KEY`（显式覆盖）；
- **免密（便利）保险库**——启动时能自动解锁（DPAPI）；
- **隐私保险库不行**：启动时 sealed，没有密码就没有钥匙，请求会一直延后。

```python
vault_mode = payload.get("mode") if payload.get("exists") else None
payload["conversion_supported"] = (
    bool(_os.environ.get("SORA_DB_KEY")) or vault_mode == "convenience"
)
```

## 3. 面板文案：不只"要不要显示"，还"说哪个理由"

上一轮我写的那句"**保险库模式（隐私与便捷）都做不到**"**现在是假的**——
便利模式做得到。而改成只讲隐私，又会犯另一个错：
**没有保险库的安装根本不存在隐私保险库，却被指责"隐私保险库锁着"。**

所以文案按配置分岔（`v-if="status.exists && status.mode === 'privacy'"`）：

- **隐私保险库**：启动时锁着，拿不到密钥；**解锁本身不改变结局**
  （解锁只对当前会话有效，下次启动又是 sealed）；
- **没有任何密钥来源**（无保险库、无 `SORA_DB_KEY`）：
  设置 `SORA_DB_KEY` 或改用免密保险库即可。

**两句话都明确了"便利保险库没有这个问题"**，因为那正是用户能做的一步。

## 4. 测试与变异

| 测试 | 断言 |
|---|---|
| `test_a_convenience_vault_now_counts_as_supported` | 真便利保险库 → `conversion_supported is True` |
| `test_a_privacy_vault_still_counts_as_unsupported` | 真隐私保险库 → `is False`（另一半） |
| `test_the_status_says_whether_a_conversion_could_actually_run` | 无库无 env → False；有 env → True（原有双向） |
| `test_the_limitation_note_does_not_give_the_wrong_remedy` | 不再出现"都做不到"、不再建议解锁、**必须区分两种理由** |

```text
MUT1 改回 bool(SORA_DB_KEY)   -> killed by [convenience_now_counts_as_supported]
MUT2 写死 True                -> killed by [privacy_still_counts_as_unsupported,
                                            status_says_whether_a_conversion…]
```

**MUT1 杀死的正是我引入的那个回归**；**MUT2 由两个方向同时杀死**，
说明这个报告不是靠"写死一边"通过的。

## 5. e2e 现在走的是"能工作"那条分支

e2e 旅程**本来就点"便捷模式"建便利保险库**（`ui.e2e.mjs` 第 206-208 行），
所以本轮之后：

```text
PASS  settings: conversion staged from the vault panel
shell ui e2e passed 11 step(s)
```

**这是本轮修复的端到端证据**：真实便利保险库 → 按钮出现 → 点击暂存成功；
而"暂存是否真的写入"由启动矩阵第 3 例（`VAULT_BOOT_MATRIX_OK`）证明。

**但要说清代价**：这条 e2e 因此**不再覆盖"不支持"那个分支**（该旅程有便利保险库，
永远走不到），"不支持"的文案与分支只剩单测覆盖。

## 6. 未做与边界（重要）

- **隐私保险库的转换仍然永远不落**：本轮只让**告知**正确，
  **没有让隐私模式能转换**。真正的修法是"解锁后在会话内停 engine → 转换 → 重建 engine"，
  **未设计、未实现**。
- **没有真实浏览器验证隐私分支的文案**：隐私模式的两句话只有**静态文案测试**，
  **没有在真实渲染里看过**（e2e 走的是便利分支）。
- **没有验证 `conversion_pending` 在隐私模式下的面板提示**：
  §6.179 我推测"隐私模式下每次启动都会写 deferred、所以会显示提示"，
  **本轮仍未验证**，仍是未确认的推断。
- **`conversion_supported` 只按 mode 判断**：它假设"便利保险库在启动时一定能解锁"。
  如果 DPAPI 换了 Windows 用户（跨用户/换机），便利保险库**解不开**，
  此时报告会偏乐观。**这种情形未测量**。
- **没有测"两个 VaultService 实例"与"`startup_unlock()` 提前"**（§6.178 遗留未动）。
- `perf_all.py` 报告 `frozen-staleness`（冻结产物比源旧）——**这是既有状态**，
  本轮改了 `app.py` 所以差距扩大，但没有重建冻结产物（不在本轮范围）。
