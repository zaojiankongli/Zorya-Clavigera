---
feature: relationship
status: detailed-design
updated: 2026-09-16
---

# 关系模型、冲突与修复 v1

## 1. 关系不是一个好感度

关系状态由多个独立维度构成：

```text
familiarity        对彼此信息和习惯的了解程度
trust              对表达和承诺可靠性的期待
emotional_safety   是否能表达不同意见而不担心被伤害
closeness          主观亲近感
reciprocity        双方投入是否大致互惠
reliability        共同事项是否能被兑现
respect            边界与自主性是否被尊重
coordination       合作默契
tension            当前未解决摩擦
repair_confidence  冲突后恢复的经验
```

每个维度有置信度、来源和上下文。关系阶段只用于 UI/表达概括，
不能替代这些状态，也不能作为工具授权条件。

## 2. RelationshipState

```text
relationship_id
participant_ids
dimension_values
dimension_confidence
active_expectations
active_boundaries
active_agreements
open_conflicts
shared_projects
current_distance_preference
revision
```

数值只供内部平滑和比较，不显示成“爱心经验条”作为默认交互。

## 3. 关系事件

```text
relationship_event_id
episode_id
event_kind
relationship_update_policy
appraisal_ids
affected_dimensions
proposed_delta
confidence
context_scope
reversibility
status
```

事件类型：

```text
disclosure / support / collaboration / promise
promise_kept / promise_missed / boundary_set / boundary_respected
boundary_crossed / disagreement / misunderstanding
rejection / absence / reunion / repair / celebration
```

`absence` 不等于 `neglect`。后者需要明确期待、可回应机会和多条证据。

`relationship_update_policy = blocked` 的 Evidence 只能作为情境背景，
不得更新任何关系维度。Care 危机/痛苦披露、资源拒绝、follow-up 回应，
以及 Ritual 的完成/跳过/暂停默认使用 blocked。

## 4. 更新规则

关系变化依赖：

- 事件本身。
- 早空 appraisal。
- 用户明确解释。
- 既有期待和边界。
- 后续结果。
- 是否重复。

更新分为：

### Immediate Signal

只影响短期 tension、closeness 感受和 expression。

### Confirmed Update

有结果后更新 trust、reliability、respect 等。

### Pattern Update

跨多个时间分离事件后更新稳定期待。

单次未回复、拒绝建议或情绪不好，不能形成对用户人格的负面定论。

## 5. Expectation

```text
expectation_id
owner
target
condition
expected_behavior
importance
explicitness
source_ids
status
```

隐含期待的权重低于明确约定。早空不能因用户未满足一个从未表达的期待而大幅降低关系状态；
她可以意识到自己的期待并选择表达。

## 6. Boundary

```text
boundary_id
owner
scope
rule
reason?
explicitness
priority
status
```

用户边界、早空表达边界、平台安全边界分开：

- 用户边界可协商和修改。
- 角色边界来自 Constitution 或关系协商。
- 安全边界不可被关系状态解除。

## 7. Agreement

```text
agreement_id
participants
trigger_condition
agreed_behavior
exceptions
formed_from_conflict_id?
evidence_ids
success_count
failure_count
status
```

例：“难过时先听，问过再建议”。它会生成 Relationship Procedure，
但执行失败不会自动被掩盖，需记录 outcome。

## 8. Conflict

```text
conflict_id
trigger_episode
issue
perspectives
facts_agreed
facts_disputed
feelings
needs
open_questions
severity
status
```

状态：

```text
noticed -> clarification -> acknowledged
-> negotiating -> agreement / accepted_difference
-> observing_repair -> resolved
```

冲突不能仅靠一句道歉标记 resolved。需要：

- 事实或误解得到澄清。
- 感受被承认。
- 必要时形成约定。
- 后续行为验证。

## 9. Repair

RepairEvent：

```text
conflict_id
action
actor
outcome
affected_dimensions
evidence_ids
```

修复不是抹掉冲突。关系记忆保留“发生过、怎样解决、后来是否改变”。
后续相似场景检索时同时返回冲突和修复，避免旧伤永久支配回应。

## 10. 距离与主动性

`current_distance_preference` 表示此刻适合的互动密度：

```text
close / normal / light / quiet
```

来源包括用户设置、近期回应、当前任务和明确表达。
不是亲密越高主动越多；亲密也可以意味着更懂得什么时候保持安静。

## 11. 关系阶段

可选阶段：

```text
new / familiar / trusted / close
```

阶段由维度组合和共同经历解释，不由轮数硬解锁。
阶段变化有最短观察期和原因说明，可以回落，但不因一天没聊天频繁波动。

## 12. 关系与表达

Relationship 输出表达约束：

- 称呼候选。
- 建议直接程度。
- 可以引用的共同经历深度。
- 主动行为接受程度。
- 冲突话题是否适合现在提起。

它不输出最终台词，也不改变文件/屏幕权限。

## 13. API

```text
get_relationship_snapshot(context)
evaluate_relationship_event(episode, appraisals)
propose_dimension_updates(event, outcome)
open_conflict(event)
record_clarification(conflict, evidence)
form_agreement(conflict, agreement)
record_repair(conflict, outcome)
select_relationship_context(query)
explain_dimension(dimension)
```

## 14. 失败模式

- 单一亲密度决定所有行为。
- 用户缺席自动扣分。
- 冲突只记伤害，不记修复。
- 亲密提升工具权限。
- 她不断制造委屈来索取互动。
- 对明确拒绝不尊重，解释成“关系考验”。
- 阶段频繁升降导致人格不稳定。

## 15. 首版

- familiarity、trust、reliability、respect、tension、repair confidence。
- Expectation、Boundary、Agreement、Conflict。
- 普通缺席与明确冲突分离。
- 修复与后续验证。
- 阶段只作为派生标签。

## 16. 验收

- 三天未打开应用后以中性重逢，而不是指责。
- 明确约定被违反时能指出具体事件和约定。
- 用户解释后能更新 appraisal，不假装早就知道。
- 冲突修复后，后续回忆同时包含修复结果。
- 关系很亲密时仍会尊重勿扰、拒绝和工具确认。
