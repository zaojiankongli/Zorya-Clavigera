---
feature: goal-explain
status: implemented
updated: 2026-10-14
implementation-baseline: f9ea2c4
implementation-state: verified-full-suite
---

# §14 explain_active_goal：「她现在在忙什么，为什么是这个」

归宿[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §14](../../spec/goals-life-v1.md)。

## 1. 先核实现状

§14 API 清单九个名字里，`update_needs` / `propose_goals` / `accept_goal` /
`arbitrate_goals` / `plan_activity` / `start|pause|resume|finish_activity` /
`record_activity_result` / `build_agenda` 都已有实现与接线，**只有
`explain_active_goal` 零命中**——用户问「她现在在忙什么、为什么是这个」
时，系统给不出不编造的答案。而 0046 的 parent_id 树、0047 的 owner、
0048 的 success_criteria 恰是这条读面的内容物：数据已齐，缺的是把它们
组织成一段诚实解释的读路径。

## 2. 契约

- **`GoalLifeStore.explain_active_goal(goal_id=None) -> dict | None`**：
  - 有 `goal_id` → 解释该 goal（任意状态，同 advance_goal 的契约——
    「为什么是这个」也可能问的是一个 failed）；
  - 无参数 → 取 `list_goals(status="active")[0]`（与 goal_wait
    producer 同行的选择）；
  - 无 active 或 goal 不存在 → **None**（静默纪律，不抛）。
- 返回四段：`goal`（get_goal 完整行，含 kind/owner/success_criteria/
  reason）、`lineage`（root-first 祖先链 `[{goal_id,title,kind}]`，走
  parent_id；seen 集合防环——手改行可造环；长度上限
  `len(GOAL_TYPE_LADDER)=4`）、`next_step`（首个 pending step 或
  None）、`active_goal_count`（选择诚实性：无参数时用户能看到「这是
  三选一里的头名」而不是误以为唯一）。
- **纯读**：源码无任何 INSERT/UPDATE/DELETE（结构 pin 固定）。
- 协议：CommandType 与 EventType 同名 `goal.explain`（command/event
  同名有先例 project.step.list）。

## 3. 落地清单

| 件 | 位置 |
|---|---|
| 读面 | `life.py::GoalLifeStore.explain_active_goal`（list_goals 与 advance_goal 之间） |
| 协议 | `messages.py::GOAL_EXPLAIN`（command + event）+ generate_protocol 重生成 |
| IPC | `handlers/autonomy.py::goal_explain`（goal_id 可选；静默 None → `{"explanation": null}`） |
| 测试 | `tests/test_goal_explain.py`（10） |

## 4. 不做

- **不做提案/解释的联动**：explain 不消费 propose（candidate 生命周期
  治理是另一片）。
- **不解释 waiting 选择**：goal_wait producer 选 active[0] 只提 wait
  提案，本片不把 wait 的理由塞进 explanation。
- **无迁移**：迁移数仍 47（纯读面）。
- **壳侧无解释 UI**；shell 不消费 goal.* 命令（既有事实）。

## 5. 验证计划（预注册）

1. `tests/test_goal_explain.py`：无 active → None；三段回答（goal +
   lineage + next_step）；根 goal 空 lineage；具名任意状态解释（failed
   带 reason）；无参数取最高优先级（SQL 抬 priority 造确定赢家——
   FakeClock 下并列顺序不定）；missing → None；环行（手造 a.parent=b,
   b.parent=a → 走链终止不挂、lineage 无重复 id）；completed step 不是
   next_step；WS goal.explain 全链（quiet null → 建树 → loud → by_id →
   missing null）；结构 pin：source 无 INSERT/UPDATE/DELETE 字样。
2. 负对照两层：A 禁 lineage 走链 → lineage 断言转红；B 无 active 时
   raise 代替 None → 静默纪律用例转红。
3. 门：定向（新 10 + goal_propose_accept/ipc_dispatch/protocol_surface/
   goal_tree/goal_owner）→ ruff 全范围 → 全量 argless pytest。

## 6. 实现记录

### 6.1 三处判断

1. **无参数取 active[0] 而不是随便一个**：goal_wait producer 在
   Life Tick 里就是这么选的——explain 回答的必须是「系统此刻默认会
   去做的那一个」，不是另一套排序的产物。
2. **lineage 的防环是必需品不是保险**：ladder 比较在写路径保证了树形，
   但手改行（掏空测试同款威胁模型）可以造环；seen 集合 + ladder 长度
   上限双保险，走链永不挂。
3. **`active_goal_count` 是选择诚实性**：无参数解释时如果只给一个
   goal，用户会以为她是唯一/最高——给出总数，把「挑了一个」说清楚。

### 6.2 负对照读数（两层各承重）

- A（lineage 走链禁用 `cursor = None`）→ **2 红**：store 层 lineage
  断言 `[] vs [value, development]` + WS 层 `[] vs [value]`。
- B（无 active 时 raise ValueError 代替 return None）→ **2 红**：静默
  纪律测试 DID RAISE + WS server fault（EndOfStream——handler 没接住，
  整条连接断，比红更响）。
- 恢复后 `git grep NEG-CONTROL` 零残留，10 全绿。

### 6.3 Verification（定向）

- `tests/test_goal_explain.py` **10 passed**；
- 相邻回归 51 passed：goal_propose_accept / ipc_dispatch /
  protocol_surface / goal_tree / goal_owner 同轮；
- ruff 全范围 `All checks passed!`（初版 4 处 E741 推导式变量名 `l`
  已改 `entry`）；
- generate_protocol 已跑（envelope.schema.json / envelope.ts /
  fixtures 重生成，随本片提交）。

### 6.4 教训

- **FakeClock 下并列顺序不定**：三行同 priority、同时间戳时
  `list_goals` 的并列顺序由 SQLite 决定——测试要确定赢家必须显式抬
  priority（`UPDATE goals SET priority = 0.9`），不能赌插入顺序。
- **结构 pin 会撞 docstring**：pin 断言 source 无 `UPDATE` 字样，
  docstring 里写了「manual UPDATE」直接撞死——已改「hand-edited
  row」。写 pin 时被固定的函数里连注释/docstring 都不能提禁词。

### 6.5 末道门

- 全量 pytest（core 下 argless）：**2368 passed / 10 skipped /
  3 xfailed**（上一切片 2358 + 本片新增 10，对账吻合，655.46s）。
