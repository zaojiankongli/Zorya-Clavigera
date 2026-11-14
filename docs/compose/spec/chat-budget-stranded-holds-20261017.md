---
feature: chat-budget-stranded-holds
status: implemented and verified (§5)
updated: 2026-10-17
baseline: 未提交工作树
---

# 同一个洞的第二个出口：聊天预算里"取消一次回复就少一点额度"

## 1. 起因：把上一轮的结论当成判据去扫另一个 scope

第 16 轮修好了 `autonomy` scope 的占用：看得见（`autonomy.status.stranded`）、
清得掉（`autonomy.reconcile`）。收尾时留了一句"这个形状可能不止一处"。
本轮把第 16 轮的问法当成判据，去扫**另一个预算 scope**：

> **哪些 scope 会被写进 `unknown`，而那条收尾路只接了其中一个？**

`ActivityBudgetStore` 用 `scope` 区分预算。全仓只有两个 scope 会写 `unknown`：

| scope | 谁写 `mark_unknown` | 谁收尾 |
|---|---|---|
| `autonomy` | `activity_execution.py` 3 处、`runs.py:743` | ✅ 第 16 轮接上 |
| `chat` | `runs.py:1588`（取消/流错误）、`runs.py:1616`（流超时） | ❌ **没有任何路径** |

全仓 `grep '\.reconcile\('` 只有一处生产调用者——**第 16 轮我自己加的那个**。
聊天侧从来没人能清。

## 2. 实测：取消长回复会永久占用当天的聊天预算

真账本、真上限（默认 200 请求 / 2,000,000 输入 / 200,000 输出）：

```text
chat held at start: {'request_count': 0, ...}
chat held after 5 unknown turns: {'request_count': 5, ...}
next chat turn allowed? False  reason: budget_exhausted
chat stranded() -> 5 attempts
```

**聊天预算是守住用户自己对话的那道闸**。5 次没定论的请求就把当天额度吃满、
下一轮直接拒绝——**她不再回话**，而用户看不到原因，也没有任何办法恢复。

触发条件都是普通操作（`runs.py`）：
- 第 1583 行 `except BaseException`：**用户取消**一条正在流式输出的回复；
- 第 1612 行 `TimeoutError`：流式超时。

判断保留为 `unknown` 本身是**对的**（已派发的请求可能已经计费，按设计不能
自动退款）。错的是**没有出口**。

## 3. 诚实定级：这是"缓慢的、看不见的漏"，不是"立刻锁死"

两点实测让严重性比第一眼低，必须写清楚：

1. **跨日自愈**。占用按 `period_id`（本地日）汇总，所以过了零点就不再计数：

   ```text
   held today:     {'request_count': 5, ...}
   more turns today? False budget_exhausted
   held tomorrow:  {'request_count': 0, ...}
   turns allowed tomorrow? True
   ```

2. **默认上限很宽**，单次占用很小（每请求 `request_count=1`、`input=8000+内容/2`、
   `output=512`）：

   | 一天内取消/超时次数 | 占请求上限 | 占输入上限 |
   |---|---|---|
   | 5 | 2.5% | 2.0% |
   | 10 | 5.0% | 4.0% |
   | 50 | 25.0% | 20.0% |

   绑定维度是 `request_count`（200 次；输入上限折算 250 次、输出 390 次）。

所以准确的说法是：**习惯性取消长回复的用户会一点点失去当天额度，而他既看不到
也清不掉**。不是"一取消就锁死"。这个定级影响修法——不需要紧急熔断，需要的是
**可见 + 可清**。

跨日还有第二个副作用：过了零点 `stranded()`（默认查当天）返回 0，**昨天的占用
被悄悄留成孤儿**——不再挡任何事，但也永远没人关闭它。

## 4. 修法：复用同一个命令，不另造一个

- **`autonomy.reconcile` 增加 `scope` 参数**（默认 `autonomy`，既有调用者语义不变），
  取值限定 `RECONCILABLE_SCOPES = {autonomy, chat}`，其它值 → `invalid_request`。
- **`autonomy.status.chat_budget` 增加 `stranded`**：`[]`=没有；`None`=读不到。
  `today` 说明额度在降，这个字段说明**为什么**。
- 响应回显 `reconciled_scope`，让调用方确认清的是哪个预算。

**没有另开 `chat.reconcile`**：两条预算本来就在**同一个账本**里（`app.py` 里
`chat_budget = budget`），按 `scope` 区分。一个命令 + 一个 scope 参数，
比两个几乎相同的命令更难写歪。

## 5. 一次"变异存活"救了自己：删掉死代码而不是补测试

第一版 handler 里我写了这段：

```python
if scope == "chat" and ctx.chat_budget is not None:
    ledger = ctx.chat_budget
```

变异测试里"删掉这段"（MUT2）**存活**。追下去发现原因不是测试不够：
`app.py:355` 是 `chat_budget = budget`——**两个属性指向同一个对象**，
所以这个分支选来选去是同一个账本，它对任何测试都不可区分。

**处理方式是删掉它，而不是补一个把假区分当真的测试。** 顺手把
"两个属性是同一个对象"这个真实不变量固定成测试
（`test_both_scopes_live_in_one_ledger`），并另加
`test_reconcile_scopes_do_not_interfere` 证明清 chat 不动 autonomy。

## 6. 验证

**端到端（真 Core + 真 WS + 真库）**：造 3 个真的 `unknown` 聊天占用
（即取消回复留下的形状），配好 gateway profile 后：

| 检查 | 结果 |
|---|---|
| `autonomy.status` 指名 chat 占用 | `['chat:turn-0:0', 'chat:turn-1:0', 'chat:turn-2:0']` |
| `scope=chat` 的 reconcile | 释放 3 个，`reconciled_scope: chat` |
| 清完后的状态 | `stranded: []`，`today` 三项归零 |
| 坏 scope | `invalid_request`（拒绝，不清错预算） |

**变异 4/4 全杀**（MUT1/MUT2 scope 被忽略、MUT3 未知 scope 放行、
MUT4 chat 占用不上报）。

**新增测试 6 个**（`test_autonomy_diagnostic.py`）：chat 占用可见、
`scope=chat` 可清、默认仍是 autonomy、未知 scope 被拒、两 scope 互不干扰、
离线档 `chat_budget` 为 None 且 reconcile 仍如实回答"空"。

**一个探针自身的错误值得记**：第一版端到端探针在**离线档**下断言 `chat_budget`
非空，结果读到 `null` 判 FAIL。核实后确认是**设计如此**——`app.py:355` 只在
非 offline profile 建聊天账本，离线档不发可计费请求，本就不该有这份预算。
改的是探针（补上 gateway profile），不是产品；并把这条行为固定成测试。

全量 pytest：见交接 §6.140。

## 7. 未做与边界

- **仍没有 UI**：命令进 IPC 了，但设置页里的按钮属于产品设计（规格第 181-182 行
  把"预算接入 UI/设置"列为未做）。
- **没有自动清理跨日的孤儿 `unknown`**。它们不再挡额度，但会永远留在库里。
  要不要清理、按什么策略清理是保留策略话题，不在本轮。
- **没有改"`unknown` 不自动退款"**，那是设计且是对的。
- 没有真跑一次"取消回复"的端到端（探针直接写库，形状与 `runs.py` 两处一致，
  但没有真的取消一个流式回合）。
- 聊天占用的**时间维度**只验到"跨日不再计数"，没有验时区变更那一类边界。
