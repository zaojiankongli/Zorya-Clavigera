---
feature: goal-accept-owner-gate
status: implemented
updated: 2026-10-14
implementation-baseline: b33872e
implementation-state: verified-full-suite
---

# §13 自主性红线：她不能替用户接受目标——accept 却不查 owner

归宿[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §13](../../spec/goals-life-v1.md)。

## 1. 先核实现状

§13 列了四条「她可以」和四条「她不能」。第二条「不能」是
**「自行接受用户的高风险目标」**——落到 §14 API，「接受」的语义入口
是 `accept_goal(candidate)`（本仓 0048 切片刚接上）。但 accept_goal
只 SELECT `status, success_criteria`：**owner 根本没被读过**。owner
='user' 或 'shared' 的 candidate 走 goal.accept 与 companion 自己的
提案待遇完全相同——红线在代码里是零检查。

风险量化：0047 之后 owner 是三份清单的分界（§3「不能混成一个待办
列表」），propose_goal 允许 owner='user'（她替用户记录目标是合法
的）；只要存在 user candidate，accept 就能替用户拍板。shared 同理——
§10 说共同项目的决定「需要用户选择时进入 waiting，不替用户决定」。

## 2. 契约

- **`accept_goal` 增查 owner**：SELECT 加 owner 列；检查顺序
  missing → status → **owner** → criteria。status 先报（「不是
  candidate」是更基础的事实），owner 次之，criteria 最后（0048 的
  检查保持原位）。
- **拒绝消息讲实际执行的检查**：`§13 她不能自行接受用户的高风险目标
  — accepting a {owner} goal is not hers to accept; only companion's
  own candidates cross this gate`。消息援引 §13，但如实说明执行的是
  owner 一刀切（user/shared 全拒），不假装存在「风险高低」的机器判断
  ——风险分级无机器承载，红线的保守方向是拒绝一切非 companion 的采纳。
- **两层守卫**：entry 检查 + UPDATE 带 `AND owner = 'companion'`
  （terminal-guard/propose-accept 的教训：单层会丢。当前 owner 无
  UPDATE 路径，第二层防的是未来写者——按构造防，不是按猜）。
- 协议/IPC 不变：ValueError 已由 goal_accept handler 透传为
  goal_error。

## 3. 落地清单

| 件 | 位置 |
|---|---|
| owner 检查 | `life.py::accept_goal`（SELECT 加 owner；entry 检查；UPDATE 守卫） |
| 测试 | `tests/test_goal_accept_owner_gate.py`（9） |

无迁移（迁移数仍 47）；协议与 IPC 零变更。

## 4. 不做

- **set_goal_status 不装 owner 语义**：它是通用写路径（pause/resume/
  abandon 对哪些 owner 合法需要单独盘点——她替用户放弃目标是否也越权
  是另一条产品线）。本片只收 semantic 入口 accept_goal。
- **「高风险」不做分级**：无风险模型，不假装。
- **user/shared candidate 的正门接受路径**：user 候选应由用户自己
  确认（壳侧无 UI，既有事实）；shared 候选的双方确认流程是 §10 的
  话题。
- **§13 其余七条的机器化**：见 §6.1 盘点，有洞的诚实记录。

## 5. 验证计划（预注册）

1. `tests/test_goal_accept_owner_gate.py`：user/shared candidate 拒
   （ValueError 含 §13 与 owner 名，行不变仍 candidate）；companion
   candidate 通（基线不回归）；检查顺序（active 的 user goal 报
   not candidate 而不是 owner）；missing → None；WS goal.accept 收
   goal_error 且行不变；结构 pin：accept_goal 源码含
   `AND owner = 'companion'`。
2. 负对照两层：A 废 entry owner 检查 → store 拒绝用例 + WS 转红；
   B 删 UPDATE 的 owner 守卫 → 结构 pin 转红。
3. 门：定向（新 9 + goal_propose_accept / goal_explain / ipc_dispatch）
   → ruff 全范围 → 全量 argless pytest。

## 6. 实现记录

### 6.1 §13 八条盘点（本片附带的地图）

| §13 条款 | 现状 |
|---|---|
| 选择多个允许活动中的一个 | ✓ plan_activity / activity_autonomy |
| 暂停、恢复或放弃**自己的**低风险目标 | set_goal_status 有 pause/resume/abandon；「自己的」未机器化（见 §4） |
| 对共同项目提出建议 | ✓ shared project proposals（0026 lifecycle） |
| 形成新的候选兴趣 | ✓ propose_goal（0048） |
| 不能无授权消费大量费用 | ✓ activity_budget 预算账本 + activity_autonomy budget gate（budget_exhausted） |
| 不能自行接受用户的高风险目标 | **本片**（owner 一刀切） |
| 不能为制造生活感编造成果 | Reflection evidence 纪律（结构性门禁） |
| 不能将「想维持关系」演变成阻止用户离开 | 无机器承载，诚实记录 |

### 6.2 负对照读数（两层各承重）

- A（entry owner 检查 `if False and str(row[2]) != "companion"`）→
  **4 红**：user 拒 / shared 拒 / 拒绝消息三条 DID NOT RAISE + WS 收
  goal.state 而非 error——entry 层的「拒绝必须发生在此刻」承重（UPDATE
  守卫拦得住写入，但拒绝消息与不动行的契约在 entry）。
- B（删 UPDATE 的 `AND owner = 'companion'`）→ **1 红**：结构 pin
  （消息：「entry check alone is how the advance path lost its
  guard」）。
- 恢复后 `git grep NEG-CONTROL` 零残留，9 全绿。

### 6.3 Verification（定向）

- `tests/test_goal_accept_owner_gate.py` **9 passed**；
- 相邻回归 35 passed：goal_propose_accept / goal_explain /
  ipc_dispatch 同轮；
- ruff 全范围 `All checks passed!`；
- 无迁移（迁移数仍 47）、协议与 IPC 零变更。

### 6.4 教训

- **UPDATE 守卫会在 entry 失守时静默空转**：负对照 A 下 UPDATE 的
  owner 守卫仍然拦住了写入（行没动），但 accept_goal 返回
  `get_goal(...)` 不查 rowcount——于是 WS 收到的是 goal.state（内容是
  未动的 candidate），不是 error。这正是「拒绝必须在 entry 以异常
  发生」的理由：靠 UPDATE 空转兜底，壳会把一次拒绝误读成一次成功。

### 6.5 末道门

- 全量 pytest（core 下 argless）：**2377 passed / 10 skipped /
  3 xfailed**（上一切片 2368 + 本片新增 9，对账吻合，657.08s）。
