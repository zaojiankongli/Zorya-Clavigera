---
feature: advance-terminal-guard
status: implemented
updated: 2026-10-13
implementation-baseline: b438b09
implementation-state: verified-full-suite
---

# advance_goal 会把 failed 复活成 done：上一片刚立的纪律被一条漏掉的 WHERE 移除

归属[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §4](../../spec/goals-life-v1.md)。

## 1. 先核实现状

`GoalLifeStore.advance_goal` 在**待办步骤数为 0** 时把目标写成 `done`。
探针读数（真库、真 store、`FakeClock`）：

```
A: 一个没有任何步骤的目标
   after ONE advance: status='done'          <- 什么都没做，却报完成

B: 两步的目标
   advance 1 -> active；advance 2 -> done；再 advance -> done（幂等，无害）

E: 一个已 failed 且带 reason 的目标
   after failed: status='failed'
   after advance: status='done' reason='做不成'   <- 失败被复活，且理由还在
```

**E 是严重的那一个。** 上一片（`goal-outcome-states-20261013.md`）刚把
「失败和放弃有原因」这条纪律立在**写路径**上，让 `failed` 必然带 reason；
本片发现 `advance_goal` 可以把那个 `failed` 改写成 `done`，**同时把
reason 留下**——于是这一行同时声称「做成了」和「做不成」。

§4 的原话是「失败和放弃有原因，不能为了叙事假装完成」。
一个能自动复活的 `failed`，正是「假装完成」的机器版本。

## 2. 缺陷的确切位置

`life.py::advance_goal` 里两条 `UPDATE goals`，**只有一条带守卫**：

```python
# 分支一（没有 pending 步骤）
"UPDATE goals SET status = 'done', updated_at = :ts "
"WHERE goal_id = :g AND status = 'active'"      # ← 有守卫

# 分支二（最后一步跑完）
"UPDATE goals SET status = 'done', updated_at = :ts WHERE goal_id = :g"
                                                 # ← 没有守卫
```

**漏掉的那个守卫就是全部差异。** 一个守卫在一条分支里写了、在另一条
忘了——这类缺陷不会报错，只会让某些路径下的终态被悄悄改写。

## 3. 契约

### 3.1 `advance_goal` 只对 active 目标有效

三条规则，缺一条就会复现：

- **终态一律不动**：任何非 `active` 目标（`failed` / `abandoned` /
  `blocked` / `completed` / `paused` / …）advance 后**状态与 reason 都不变**。
  已经失败的不能靠「再推一步」复活——要重来必须显式改回 active，
  那是一个**人**或一个**明确的门**做的决定，不是推进一步顺手发生的。
- **守卫写在 SQL 的 WHERE 里**，而不是 Python 的 if：两条 UPDATE 都要带，
  这样**将来新增第三条写入路径也不会漏**。用 Python 分支去挡，等于把
  同一条规则复制到每个调用点。
- **不抛异常**：`advance_goal` 的返回是「当前真相」，因此对终态目标
  返回它自己的现状即可。抛错会把一个只读式的追问变成故障。

### 3.2 没有步骤就不许报完成

`steps=[]` 的目标调 advance，**不得**变成 `done`。理由：步骤数是
「还剩多少计划」的代理，不是「做成了多少」的度量——零步骤的目标
（`create_goal(steps=None)` 就能造出来）第一步就完成，等于凭空造出
一个成功。

修法：分支一（`pend is None`）**只在确实存在过步骤且全部完成时**才写
`done`；一个从未有过步骤的目标保持 `active`。

### 3.3 `completed` 与 `done` 的关系不变

沿用上一片的结论：`done` 是 `advance_goal` 写的遗留值，不改名为
`completed`。本片只收紧**谁能被写成 `done`**。

### 3.4 不做

- **不实现 `success_criteria` 验收门**（§4 四条）：需要真模型评估，属 F1。
- **不改 goal_steps 的状态机**。
- **不新增迁移**：本片不改 schema。
- **不动 `set_goal_status`**（上一片已固定）。

## 4. 验证计划（预注册数字）

1. `tests/test_advance_terminal_guard.py`：
   - **核心回归**：对 `failed`/`abandoned`/`blocked`/`completed`/`paused`
     目标调 `advance_goal`，状态与 reason **逐字不变**（参数化五态）；
   - **两条 UPDATE 都带守卫**（源码断言，缺一条即红——这是 §2 那个缺陷
     的结构性 pin，否则将来再有人只改一条分支会重新漏掉）；
   - **零步骤目标 advance 后仍是 `active`**，不是 `done`；
   - 正常两步目标：1 次 → `active`，2 次 → `done`（不回归）；
   - 对终态重复 advance **幂等**；
   - **`failed` + reason 的目标 advance 后 reason 不被清空也不被保留成
     矛盾组合**（即：要么整体不动，要么 reason 随之失效——本片取前者）。
2. **负对照**：删掉分支二的 `AND status='active'` → 核心回归转红。
3. 既有回归：`test_goals_decision`、`test_goal_outcome_states`、
   `test_initiative_arbitration`、`test_ipc`、`test_architecture_layers`。
4. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py`
   （迁移仍 43）→ `perf_all.py --quick`。

## 5. 风险

- **`paused` 目标不许 advance**：这可能与既有调用方期待（暂停中也能推）
  冲突。§4 的状态机把 `paused` 列为终态之一，且 §5 说「她自己的低优先级
  活动可以暂停，但保留恢复点」——恢复点意味着**先恢复再推**。
  若全量出现用例依赖暂停中可推进，按本片结论改写，不放宽守卫。
- **`done` 的幂等性**：对已 `done` 的目标再 advance 现在是 no-op，
  与原行为一致（原行为也是写成 `done`），不引入回归。

## 6. 实现记录

### 6.1 落地清单

| 件 | 位置 |
|---|---|
| 终态短路 | `life.py::advance_goal` 入口读 `goals.status`，非 active 直接返回现状 |
| 两条 UPDATE 都带守卫 | 同上，`AND status = 'active'` |
| 无步骤不报完成 | 同上，新增 `ever_had` 计数 |
| 测试 | `tests/test_advance_terminal_guard.py`（12） |

### 6.2 三处实现时的判断

1. **守卫写两遍，且是刻意的**。入口的 `if status != 'active': return`
   与 SQL 里的 `AND status = 'active'` 是**两层**，不是重复：前者让终态
   目标**连步骤都不被消费**（否则 failed 目标的步骤会被悄悄标 done，
   历史被改写而状态列看不出来），后者保证**将来新增的第三条写入路径
   也继承这条规则**。只留前者，则 §2 那个「一条分支有守卫一条没有」
   的形状会原样重现。
2. **终态不抛异常**：这个方法回答的是「这个目标现在的真相是什么」，
   对一个已完成的目标提问是正常提问。抛错会把追问变成故障。
3. **未知 goal 返回 None 而不是报错**：与既有 `get_goal` 形状一致。

### 6.3 负对照（两次，因为第一次只红了一条）

- 只删掉第二条 UPDATE 的守卫 → **只有结构 pin 转红**（1 条）。这说明
  入口那道短路已经把行为挡住了，但也说明**结构 pin 是独立的一层**。
- 再把入口短路也去掉 → **3 条转红**（`failed` 复活、步骤被消费、结构 pin）。

两次对照合起来说明：**行为用例与结构用例各自独立地承重**，不是互相
重复。移除后已全部恢复，`grep 'NEGATIVE CONTROL|if False'` 零残留。

### 6.4 Verification

- `tests/test_advance_terminal_guard.py` **12 passed**：
  **核心回归**——`failed`/`abandoned`/`blocked`/`completed`/`paused`
  五个非 active 态逐个参数化，advance 后**状态与 reason 逐字不变**；
  **advance 失败目标不消费其步骤**（两条都还是 `pending`）；
  连续 advance 三次也不会出现「status=done 而 reason=做不成」的矛盾行；
  **零步骤目标第一次 advance 仍是 `active`**；
  两步目标 1 次→`active`、2 次→`done`（不回归）；
  对已 done 目标重复 advance 幂等；未知 goal 返回 None；
  **结构 pin**：两处 `UPDATE goals SET status='done'` 都带
  `AND status='active'`（且按 `UPDATE goals` 计数，避免把
  `goal_steps` 的 done 写算进来）。
- 定向 **60 passed**：上表 + `test_goals_decision`、
  `test_goal_outcome_states`、`test_initiative_arbitration`、
  `test_ipc`、`test_architecture_layers`。
- 全量 pytest：见 §6.6。

### 6.5 未做（明确不冒充）

- **`success_criteria` 验收门未实现**（§4 四条）：需要真模型评估，属 F1。
  因此「完成」仍然只看步骤是否跑完——本片收紧的是**谁能被写成 done**
  与**零步骤不得完成**，不是完成判据本身。
- **`done` 未改名** `completed`（沿用上一片结论）。
- **不改 goal_steps 状态机、不新增迁移**。

### 6.6 末道门

- 全量 pytest **2228 passed / 10 skipped / 3 xfailed**（1471s），零失败。
- ruff 0.16.8 全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**（迁移仍 **43**，本片不建表）。
- `perf_all.py --quick` **PERF_ALL_OK**（8 步 45.7s）。
- 协议未改动，故无需重生成。
- 全量里出现一条 `PytestUnhandledThreadExceptionWarning`；单跑本片与相邻的
  goals 测试都不复现，**与本片无关**，未追（记在此以免下一轮误认成新问题）。