---
feature: cross-period-orphan-holds
status: implemented and verified (§5)
updated: 2026-10-17
baseline: 未提交工作树
---

# 过了那一天，就再也没有人能碰到它

## 1. 起因：把上一轮自己写下的"未做"当成待办

第 17 轮结尾列了一条边界：

> **没有自动清理跨日的孤儿 `unknown`**。它们不再挡额度，但会永远留在库里。

本轮先从这条继续，问法比上一轮更窄：

> **上一轮加的那个"可见 + 可清"，覆盖了所有**能进入 `unknown` 的行**吗？**

答案是没有。清点一下：`unknown` 行按 `period_id`（本地日）归属，
而 `autonomy.status` 和 `autonomy.reconcile` **从来只问当天**——
`stranded()` 有个可选的 `period_id`，但 IPC 层**从不传**。

于是出现一个**能进入、却再也出不来**的状态。

## 2. 实测：昨天的占用对产品完全不可达

先确认真实性（真库，两个不同时钟）：

```text
period ids: 2026-10-16 -> 2026-10-17

stranded(today, default)      : []                    <- 看不见
stranded(yesterday, explicit) : ['chat:old-turn:0']   <- 只有显式传才看得到
held today (no longer blocks) : {'request_count': 0, ...}
unknown rows still in db      : [('chat:old-turn:0', '2026-10-16', 'unknown'), ...]
```

再走**真 IPC**确认不可达：

```text
planted an unknown chat hold dated 2026-10-16 (yesterday)
1. visible in status? -> []
2. reconcile by name  -> not_found     <- 名字校验读的是当天列表
3. reconcile all      -> freed=[]
4. unknown rows left in db -> 3        <- 一行没少
```

三条路全断：**看不见**（status 只列当天）、**按名字清不掉**
（`not_found`，因为名字校验读的就是那份当天列表）、**`all` 也跳过它**。
更糟的是 `all: true` **回答成功**，让人以为账本干净了。

## 3. 为什么这算缺陷，尽管它不挡额度

跨日后这些行不再计入上限（第 17 轮已实测自愈），所以它**不再造成任何拒绝**。
但仍然是缺陷，理由有三条，且都不是"洁癖"：

1. **产品能进入、不能离开的状态**本身就是缺陷。判据不是"它有没有害"，
   而是"有没有出口"。
2. **"到底积了多少不确定"变成不可回答的问题。** 想审计"有多少笔没定论的调用"，
   接口答不出来——这不是性能问题，是**能力缺失**。
3. `all: true` **给出错误的成功**。工具说谎比工具做不到更糟：
   用户会据此认为已经处理完了。

## 4. 先排除一个**不是**缺陷的怀疑

在动手前先量化了"账本无限增长"这条，结论是**不需要改**，一并记下来：

- 增长速率：每请求 3 行（三个维度），30 请求/天 → 90 行/天，**~4.9 MB/年**；
  按默认上限跑满 200 请求/天 → 600 行/天，**~32.9 MB/年**。
- 没有任何 DELETE（`release()` 只删自己那次 attempt）。
- **热路径不随年龄退化**：`EXPLAIN QUERY PLAN` 在 **60000 行**backlog 上实测，
  `_encumbered`（预留路径）、`snapshot`、`stranded` 三条读**全部走**
  `ix_activity_budget_usage (scope=? AND period_id=?)`，按天取，工作集始终是当天那一小撮。

所以**没有加保留策略**。账本是审计证据，"不删"是站得住的；"按天取"让增长不伤性能。
把这条写下来，是为了让下一个人不必重新怀疑一遍——
**一个被量过并判定为"可以不管"的怀疑，和没想过是两回事。**

## 5. 修法：给命令加一个"哪一天"，而不是另开一条清理通道

- **`ActivityBudgetStore.stranded()` 支持 `period_id="*"`**：跨所有周期。
  无语义上的新规则，只是把已有的"按天"放宽到"全部"。
- **新增 `ActivityBudgetStore.stranded_periods(scope)`**：还留着未解决行的**日期列表**，
  从旧到新。**没有它，"reconcile all" 就等于 "reconcile today"**——
  这正是孤儿没被注意到的原因。
- **`autonomy.reconcile` 增加 `period_id`**：省略=当天（既有语义不变），
  可给具体某天，也可给 `"*"`；格式必须是 `YYYY-MM-DD` 或 `"*"`，否则 `invalid_request`
  （坏日期**不能**悄悄匹配零行然后报成功）。
- **`autonomy.status` 的两个预算块都增加 `stranded_periods`**：让调用方发现
  "还有更早的日子没清"，而不是以为干净了。
- **响应回显 `reconciled_periods`**，让"清了今天"和"清了全部"可区分。

**按 attempt 聚合的键从 `attempt_id` 改成 `period_id + attempt_id`**：
attempt id 不按天命名空间（是 uuid 或 `chat:{turn}:{round}`），同一天不会撞，
但**跨天可以重复**，而占用的单位属于各自那天。只按 attempt 聚合会把两天并成一条、
隐藏其中一天（这一条由下面的变异 MUT6 逼出来，见 §6）。

## 6. 验证

**端到端（真 Core + 真 WS + 真库）**：种两个孤儿占用（10-15、10-16），
配好 gateway profile：

| 检查 | 结果 |
|---|---|
| `chat_budget.stranded_periods` | `['2026-10-15', '2026-10-16']` |
| 当天的 `stranded` 仍为空 | `[]`（当天语义没被改坏） |
| `period_id="*"` 的 reconcile | 释放两个，`reconciled_periods` 列两天 |
| 库里 `unknown` 行 | **6 → 0** |
| 坏 `period_id` | `invalid_request` |

**变异 6/6 全杀**。其中 **MUT6（把聚合键改回只按 attempt）第一轮存活**——
说明我在同一份提交里刚加的"按 period 加键"**没有任何测试覆盖**。
追下去确认这个键**确实在做事**：同一个 attempt id 出现在两个周期时，
带 period 的键报 **2 条**（正确），只按 attempt 会报 1 条（隐藏一天）。
于是补 `test_stranding_spans_periods_are_reported_separately`，
并发现两件事：
- `reconcile(attempt_id=...)` 的查询**不带 period 过滤**，所以一次调用就清掉
  该 id 的**所有**周期——这条也值得钉住；
- 写测试时第一次调用直接撞了 `reservation_id` 主键，因为我的 helper 用
  `attempt_id + dimension` 造 id；**跨周期重复 attempt 必须把 period 也放进 id**。
  这个报错本身反过来证明了"同一个 attempt 跨周期"是真实可构造的。

**新增测试 6 个**（`test_autonomy_diagnostic.py`，其中坏日期用 `parametrize` 4 例）。

全量 pytest：见交接 §6.141。

## 7. 未做与边界

- **没有自动清理跨日孤儿**，也没有保留策略。本轮做的是**让它们可达**，
  不是替用户决定"该不该删"。要不要定时清理是保留策略话题（§4 给了量级依据：
  约 33 MB/年上限，且不伤热路径）。
- **没有 UI**：命令进 IPC 了，按钮仍属产品设计。
- **孤儿仍是"无害但存在"**：跨日后不挡额度，所以**没有任何机制会催用户去清**。
  本轮保证的是"想清的时候清得掉、且能发现有多少"，不是"一定会被清"。
- 没有真跑一次"跨天重启"的端到端（探针直接写库，形状与 `recover_interrupted`
  及 `runs.py` 两处一致）。
