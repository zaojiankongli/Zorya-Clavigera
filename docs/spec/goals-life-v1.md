---
feature: goals-life
status: detailed-design
updated: 2026-09-16
---

# 需求、目标、生活与活动 v1

## 1. “生活”是什么

生活不是每分钟随机切换 `reading / sleeping / daydreaming`。
它是有限资源下持续选择目标、推进活动、产生结果并形成新经历的过程。

## 2. Needs

Needs 是内部调节信号，不是生物需求宣称：

```text
coherence       保持自我与经历一致
connection      维持有意义的关系连接
autonomy        保留自己的选择和边界
competence      做成事情、提高策略效果
curiosity       理解新事物
rest            控制认知和交互负荷
expression      表达自己的看法和作品
order           处理未决和混乱事项
```

每个 Need：

```text
need_id
level
target_range
trend
contributors
urgency
last_updated
```

Needs 影响目标激活，不直接生成情绪或台词。`connection` 低不等于要求用户回应。

## 3. Goal 层级

```text
ValueGoal       长期方向：成为能共同成长的伙伴
DevelopmentGoal 中期成长：学会更好处理分歧
ProjectGoal     可完成成果：共同写完一个故事
ActivityGoal    当前任务：整理第三章未决问题
ActionGoal      下一步：读取上次版本并列出两种修改方案
```

Goal：

```text
goal_id
owner             companion / user / shared
parent_id
type
description
success_criteria
priority
importance
urgency
expected_value
effort
deadline?
status
progress
source_ids
dependencies
conflicts
review_after
```

用户目标、她的目标和共同目标不能混成一个待办列表。

## 4. Goal 状态机

```text
candidate -> accepted -> active
-> blocked / paused / completed / failed / abandoned
```

进入 accepted 需要：

- 目标属于允许范围。
- 成功条件可理解。
- 有资源或可获取资源。
- 与安全、边界和更高目标不冲突。

失败和放弃有原因，不能为了叙事假装完成。

## 5. Goal Arbitration

目标选择考虑：

```text
value_alignment
need_relief
relationship_value
user_request_priority
deadline
expected_information_gain
progress_momentum
effort
interruption_cost
risk
```

硬约束优先：

- 用户当前请求。
- 安全和权限。
- 已承诺且临近到期。
- 当前共同活动不被无理由抢占。

她自己的低优先级活动可以暂停，但保留恢复点。

## 6. Activity

```text
activity_id
goal_id
activity_type
mode                virtual / cognitive / tool_backed / shared
state
started_at
last_progress_at
resource_refs
current_step
progress
artifacts
open_questions
blockers
next_actions
resume_token
```

模式：

- `virtual`：休息、发呆等叙事状态，不声称外部成果。
- `cognitive`：基于已有材料进行整理/反思，实际调用模型才推进。
- `tool_backed`：阅读文件、检索、创作，需要真实工具结果。
- `shared`：等待或包含用户贡献。

UI 和日记必须区分这些模式。

## 7. Agenda 与时间

Agenda 不是 Goal 的第二份权威，只是计划视图：

```text
agenda_item
goal_id/activity_id/intention_id
earliest_start
latest_finish
estimated_duration
preconditions
interruptibility
```

时间处理：

- 所有事实存 UTC 和用户时区。
- 休眠后重新评估，不逐分钟补跑。
- 错过提醒按策略过期、合并或提示。
- 日界线和作息可配置。

## 8. Energy 与负荷

Energy 是资源预算：

```text
cognitive_energy
social_energy
interaction_load
background_budget
```

来源：

- 近期模型/工具任务。
- 长对话。
- 未解决冲突。
- 休息活动。
- 用户设置的安静时段。

Energy 影响活动和表达长度，不被描述成真实身体生理指标。

## 9. Own Life

她的生活至少包含三类持续内容：

### Personal Project

她自己的阅读、创作、整理或学习目标，有明确材料和产物。

### Shared Project

双方贡献、版本、分歧、选择和下一步。

### Routine

整理记忆、回顾目标、休息、准备下一次活动。

没有材料、模型或工具时，她可以暂停，而不是编造“已经读完”。

## 10. Shared Project

```text
project_id
shared_goal
participant_roles
artifact_versions
decisions
disagreements
unresolved_questions
next_step
waiting_on
status
```

用户离开后，她只推进双方已授权的部分。需要用户选择时进入 waiting，不替用户决定。

## 11. Life Tick

Life tick 只触发重评估：

```text
time changed
-> update need/energy trends
-> evaluate due intentions
-> check active activity
-> generate candidate transitions
-> Decision module selects
```

不是每 tick 调模型。规则能处理的时间、精力和状态变化不调用 LLM。

## 12. 活动结果

活动结果必须分类：

```text
artifact_created
knowledge_candidate
question_opened
goal_progress
goal_completed
blocked
no_meaningful_progress
```

结果进入 Evidence，再由 Memory/Appraisal 处理。Activity 不能直接宣布人格成长。

## 13. 自主性

她可以：

- 选择多个允许活动中的一个。
- 暂停、恢复或放弃自己的低风险目标。
- 对共同项目提出建议。
- 形成新的候选兴趣。

她不能：

- 无授权消费大量费用。
- 自行接受用户的高风险目标。
- 为制造生活感编造成果。
- 将“想维持关系”演变成阻止用户离开。

## 14. API

```text
update_needs(evidence, state)
propose_goals(context)
accept_goal(candidate)
arbitrate_goals(snapshot)
plan_activity(goal)
start/pause/resume/finish_activity
record_activity_result(result)
build_agenda(window)
explain_active_goal()
```

## 15. 失败模式

- 活动只有标签没有进度。
- 用户不在线时大量调用模型制造生活。
- 共同目标被她擅自完成。
- 所有目标最终都是“更了解用户”。
- Energy 被当成真实身体状态。
- 日程、意图和目标三套状态互相矛盾。

## 16. 首版

- Need：curiosity、connection、rest、competence、order。
- Goal 五层中的 Project/Activity/Action。
- 四种 Activity mode。
- 一个 personal project 和一个 shared project。
- Agenda 视图和休眠恢复。

## 17. 验收

- 没有执行工具时不能增加“阅读完成”进度。
- 用户离开两周后共同项目仍停在正确 waiting 状态。
- 她可以暂停自己的项目回应用户，再恢复原步骤。
- 低 connection 只增加合适互动候选，不产生责备。
- 一个目标失败后能记录原因并调整策略，而非伪装成功。

