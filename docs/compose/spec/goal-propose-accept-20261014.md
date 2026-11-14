---
feature: goal-propose-accept
status: implemented
updated: 2026-10-14
implementation-baseline: 4a30432
implementation-state: verified-full-suite
---

# §4 的 candidate 是死状态：没有入口，也没有成功条件

归宿[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §4](../../spec/goals-life-v1.md)。

## 1. 先核实现状

§4 状态机画了 `candidate -> accepted -> active -> …`，进入 accepted 有四条
条件，其中「**成功条件可理解**」是唯一可机器检查的一条。但从
outcome-states 切片起记录在案：candidate/accepted 在 `GOAL_STATUSES`
闭集里，**没有任何写入者**——状态机上多出的两个节点从未接上任何入口；
`success_criteria`（§4 Goal 字段块点名）也不存在。

没有入口，四条件无从谈起；没有 criteria 列，条件之二是空检查。本片
一次把两件补上：propose 出生 candidate、accept 收窄到 candidate 且
复核 criteria。

## 2. 契约

- **迁移 0048**：`goals.success_criteria`（TEXT，可空）。存量 NULL 是
  诚实的——快路径 `create_goal` 直建 active（§16 口径），从未问过
  criteria，不编造回填。
- **`propose_goal(..., success_criteria)`**：status='candidate'，出生
  即要求 criteria 非空。拒绝消息只讲实际执行的检查
  （「§4 requires 成功条件可理解 before acceptance」），不假装其余
  三条（允许范围/资源/不冲突）存在。
- **`accept_goal(goal_id)`**：candidate→accepted。三层守卫——入口状态
  检查、criteria 复查（防被掏空的 candidate）、UPDATE 带
  `AND status = 'candidate'`（terminal-guard 的教训：entry 检查单独
  存在时 advance 路径丢过守卫）。
- **accepted→active 不加新方法**：set_goal_status 已允许非终态转移，
  完整链 propose→accept→set_goal_status("active")。

## 3. 落地清单

| 件 | 位置 |
|---|---|
| 迁移 0048 | `db.py::_apply_0048_goal_success_criteria`（`_ensure_column`，无回填） |
| 共享校验/插入 | `life.py::_check_goal_shape`（kind/owner/parent+ladder）、`_insert_goal_row`（单条 INSERT 含 :st/:sc） |
| propose | `life.py::propose_goal`（criteria 出生检查 → insert status="candidate"） |
| accept | `life.py::accept_goal`（entry 状态 + criteria 复查 + 带守卫 UPDATE） |
| 协议 | `messages.py::GOAL_PROPOSE/GOAL_ACCEPT`（`goal.propose`/`goal.accept`）+ generate_protocol 重生成 |
| IPC | `handlers/autonomy.py::goal_propose/goal_accept`（ValueError → goal_error） |
| 测试 | `tests/test_goal_propose_accept.py`（13） |

## 4. 不做

- **四条件只装可检查的一条**：允许范围/有资源/不冲突无机器承载，不
  假装。
- **create_goal 快路径不动**：直建 active 仍是 §16 首版口径，
  criteria=NULL 诚实表示「从未问过」。
- **candidate 生命周期治理**（过期提案、与 Life Tick/Decision 的
  消费关系）是另一片。
- **壳侧无提案 UI**；shell 不消费 goal.* 命令（既有事实）。

## 5. 验证计划（预注册）

1. `tests/test_goal_propose_accept.py`：proposal 进 candidate 带
   criteria（owner 默认 companion）；空/空白 criteria 拒绝且不留行；
   propose 遵守 shape 规则（ladder 攀爬 + 野 owner）；accept 到
   accepted 保留 criteria；only-a-candidate（active/completed 都拒）；
   missing→None；掏空测试（propose 后直 UPDATE criteria=NULL → accept
   拒且状态仍 candidate）；端到端链 propose→accept→active→advance；
   candidate 可带 reason 被 abandoned；两条读面带 criteria；fresh
   迁移有列；WS propose/accept/空 criteria/非 candidate 四路；结构
   pin：accept_goal 源码含 `AND status = 'candidate'`。
2. 负对照四层：A 废 propose 出生检查 → vague 用例转红；B 废 accept
   criteria 复查 → 掏空测试转红；C 废入口状态检查 → only-a-candidate
   转红；D 删 UPDATE 守卫 → 结构 pin 转红。
3. 门：定向（新 13 + 相邻 goal/ipc 测试）→ ruff → doc_claims（迁移
   47）→ 全量 argless pytest。

## 6. 实现记录

### 6.1 三处判断

1. **出生即要求 criteria**：没有 criteria 编辑路径，模糊 candidate 会
   被困死在没有出口的一步——propose 是检查成本最低的时刻。
2. **accept 三层而不是一层**：terminal-guard 切片证明了「entry 检查
   + 带守卫 UPDATE」两层各自承重；criteria 复查是第三层，防的是
   直改数据库把 candidate 掏空后再走正门。
3. **create_goal 与 propose_goal 分道**：快路径服务 §16（直建 active，
   零摩擦），propose 服务 §4（慢路径，带检查）。两者的 shape 校验
   收进 `_check_goal_shape` 共享，词表不漂移。

### 6.2 负对照读数（四层各承重）

- A（`if False and not cleaned` 于 propose_goal）→ **2 红**：
  出生检查用例 DID NOT RAISE + WS vague propose 收到 goal.state 而非
  error。
- B（`if False and not str(row[1] or "").strip()` 于 accept_goal）→
  **1 红**：掏空测试 DID NOT RAISE——复查层承重。
- C（`if False and str(row[0]) != "candidate"` 于 accept_goal 入口）→
  **1 红**：only-a-candidate 的报错文案变成 criteria 消息（active
  goal 的 criteria 是 NULL，先撞上复查）——入口层的消息精确性承重。
- D（删 UPDATE 的 `AND status = 'candidate'`）→ **1 红**：结构 pin
  失败（消息正是「entry check alone is how the advance path lost its
  guard」）。
- 恢复后 `git grep NEG-CONTROL` 零残留，13 全绿。

### 6.3 Verification（定向）

- `tests/test_goal_propose_accept.py` **13 passed**；
- 相邻回归 103 passed：goal_tree / goal_owner / goal_types /
  goal_outcome_states / goal_status_terminal_guard /
  advance_terminal_guard / ipc_dispatch 同轮；
- ruff 全范围 `All checks passed!`；
- generate_protocol 已跑（envelope.schema.json / envelope.ts /
  fixtures 重生成，随本片提交）；
- doc_claims：迁移 **47**（handoff §6.119 声明处）+ DOC_CLAIMS_OK。

### 6.4 教训

- **插入 handler 时误删了邻函数 def 行**：`goal_propose` 落表时把
  `async def autonomy_configure` 的 def 行删掉，函数体悬垂——ruff
  当场拦住。相邻行编辑要连 def 行一起核对。
- **CommandType 手滑 title-case**：`GOAL_PROPose_*` 写了两次才改对，
  grep 验证后收工——协议常量改完要回读一遍。
- **shape pin 迁入共享 helper**：test_goal_tree/test_goal_owner 两处
  结构 pin 原固定在 create_goal 源码上，校验收进 `_check_goal_shape` 后
  自然转红——pin 跟着承重代码走，两处都改为固定 helper 并断言两入口
  都调它。

### 6.5 末道门

- 全量 pytest（core 下 argless）：**2358 passed / 10 skipped /
  3 xfailed**（上一切片 2345 + 本片新增 13，对账吻合）。
