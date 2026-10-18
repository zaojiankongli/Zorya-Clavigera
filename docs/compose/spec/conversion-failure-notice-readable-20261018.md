---
feature: conversion-failure-notice-readable
status: raw Core English removed from the sentence; reason kept labelled; real failure rendered
updated: 2026-10-18
baseline: 未提交工作树
---

# 失败提示读不通：中文句子里塞着 Core 的英文异常

## 1. 起因：上一轮的截图里已经看见了，但那是"延后"文案

§6.181 的截图里，隐私面板显示过这么一行：

```text
上次转换未能完成: no database key available at startup (the vault is sealed)。
重试将再次安排在下次启动时进行。
```

当时我修的是"**延后**被当成失败"（deferred ≠ failed）。
**但那一行本身还有个问题没修**：`lastConversionError` 是 **Core 的原始英文**
（`backup.py` 写的是 `f"conversion failed: {exc}"`），
**被直接插进中文句子的中间**。中文读者读到的是
"上次转换未能完成: conversion failed: [Errno 21] Is a directory: …。重试会…"。

**修 deferred 只是让这行少出现，没有让它在出现时读得通。**
而它恰恰是**真正出问题时**用户唯一看得到的一句话。

## 2. 修法：句子归句子，诊断归诊断

```html
<p data-testid="vault-convert-failed" role="alert">
  上次转换未能完成。重试会再次安排在下次启动时进行。
</p>
<p data-testid="vault-convert-failed-reason">
  技术原因（供排查）：{{ lastConversionError }}
</p>
```

- **主句是纯中文**，不含任何 Core 原始文本；
- **原始原因不丢**——它在**单独一行**、**标注"供排查"**、**样式弱化**（不是警报色）。
  引导日志早滚没了，这段文本是用户/支持唯一的线索，**删掉才是错的**；
- `.vault-db-detail` 用 `overflow-wrap: anywhere`：那是异常字符串，可能含长路径。

## 3. 一句我**故意不写**的话

我没有加"磁盘上的数据没有被改动"。**理由**：失败可能发生在
`adopt_converted_database`（换主文件）**中途**，而"adopt 中途失败"是
**已记录的未测情形**。写着"数据没被动"就**是猜**。

（"Nothing was modified" 在**延后**路径上是确定成立的——那里什么都没做——
但**这个推理不能搬到失败路径上**，措辞也就不该沿用。）

## 4. 真渲染：11 步全过

给 §6.181 的旅程加了 **PHASE B**：写一份**与 Core 完全同形**的失败结果
（`converted: false, deferred: false, error: "conversion failed: [Errno 21] Is a directory: …"`），
刷新页面后真渲染。截图 `dist/vault-privacy-e2e/privacy-vault-failed.png`：

```text
PASS  a real failure renders its own notice
      上次转换未能完成。重试会再次安排在下次启动时进行。
PASS  the primary sentence carries no raw English error text
PASS  the raw reason is kept on its own labelled line
      技术原因（供排查）：conversion failed: [Errno 21] Is a directory: 'state.db.enc-candidate'
PASS  the deferral notice is gone once a real failure is recorded — deferred=0
```

**诚实说明**：PHASE B 的 payload 是**手写的**（形状照抄 Core 的 writer）。
因此那一屏里**标记文件与失败结果并存**，**这个组合在真实状态下不可达**
（延后会保留标记、失败会消费标记）。这一段验证的是**通知的排版**——
也正是我改的东西；**Core 的 writer 由 Python 测试覆盖**。

## 5. 顺带查出一个更危险的相邻问题

既然面板"看到 `deferred` 就显示延后提示、并且**不显示**失败提示"，
那么**如果一次真实失败被记成 `deferred: true`，失败就会被藏在延后提示后面**，
用户**永远不知道转换坏了**。

查 `test_a_failed_attempt_is_recorded_where_the_shell_can_see_it`：
它断言了 `converted is False`、有 `error`、有 `at`，**但没有断言 `deferred is False`**。
→ **补上**，并在注释里写明理由。**变异 MUT2（把失败记成 deferred）被杀**。

## 6. 测试与变异

| 测试 | 断言 |
|---|---|
| `test_the_failure_notice_does_not_embed_the_raw_core_error` | 主句**不得**出现 `lastConversionError`；必须有独立的 reason 元素**且**该元素里才是它 |
| `test_the_failure_notice_makes_no_data_safety_claim` | 负对照：主句不得出现"未被改动/没有被动"等**未经验证**的保证 |
| `test_a_failed_attempt_is_recorded_where_the_shell_can_see_it`（补强） | 真实失败**必须** `deferred is False` |

```text
MUT1 把原始错误塞回主句    -> killed by [failure_notice_does_not_embed_the_raw_core_error]
MUT2 把失败记成 deferred   -> killed by [a_failed_attempt_is_recorded_where_the_shell…]
MUT3 去掉独立的 reason 行  -> killed by [failure_notice_does_not_embed_the_raw_core_error]
```

## 7. 旅程又踩了一个坑（记下来）

把 paths 从 Python 打回来时，我在**注释里用了反引号**包住 `backups`——
而那一整段是 **JS 模板字符串**，**反引号直接把它截断了**，
报错是 `SyntaxError: Unexpected identifier 'backups'`（`node --check` 定位到行）。
**在模板字符串里写任何东西都要先看有没有反引号或 `${`。**

## 8. 未做与边界（重要）

- **仍未修核心缺陷**：隐私保险库的转换**依然永远不落**。
  本轮修的是"出错时读不读得通"，与"能不能成功"是两件事。
- **PHASE B 是手写 payload**（见 §4 的诚实说明）；
  **真实 Core 失败 + 真渲染的贯通没有做**（要造一个真失败再让 Core 写结果文件）。
- **Core 侧其他英文文案未审查**：本轮只处理了转换结果这一条。
  `PlaintextDatabaseWithKeyError` / `SchemaTooNewError` 等**启动日志**是英文
  （面向排查，可接受），**但它们是否也会出现在某个 UI 面上没有查**。
- **`技术原因（供排查）` 这行对普通用户是否该默认展开**没有验证——
  也许应该折叠在"详情"里。**未测量、未决策**。
- **旅程仍不在常规门禁**（组件表在并发写入者地盘、要起 Core+vite），**按需运行**：
  `uv run python scripts/e2e_vault_privacy.py`。**没人跑就等于没人验。**
- 其他开放项不变（真断电、跨机恢复、GiB 规模、`keep_days` 未接 IPC、
  `conversion_supported` 只看 mode 等）。
