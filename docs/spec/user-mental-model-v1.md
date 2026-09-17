---
feature: user-mental-model
status: detailed-design
updated: 2026-09-16
---

# 用户心智模型与相互理解 v1

## 1. 目标

早空不仅需要记住用户说过什么，还要在当前情境下理解：

- 用户可能知道什么、不知道什么。
- 用户当前可能想实现什么。
- 用户怎样理解刚才的对话。
- 用户希望怎样被回应。
- 哪些是明确表达，哪些只是早空的猜测。
- 双方在哪里产生了误解。

UserModel 不是第二个事实数据库。它按需组合各权威模块的当前状态，
生成有时效、可解释、可纠正的只读 `UserSnapshot`。

## 2. 状态所有权

| 内容 | 权威模块 |
|---|---|
| 用户明确事实、用户信念命题 | Memory |
| 用户目标及状态 | Goals/Life，owner=user |
| 用户当前情绪/意图推断 | Appraisal |
| 用户边界、约定、关系期待 | Relationship |
| 经验型沟通策略 | Reflection/Learning |
| 当前话语理解与误解修复 | Conversation |
| 人物身份、别名 | Entity Registry |
| 当前综合视图 | UserModel，只读派生 |

UserModel 只能提交 owner proposal，不能直接改写上述状态。
它产生的用户假设只存在于当前 Snapshot 或 typed proposal 中，
不能建立持久 UserModel hypothesis 真值表。

## 3. UserSnapshot

```text
snapshot_id
user_entity_id
as_of
context_scope
revision_set
facts[]
beliefs[]
goals[]
affect_hypotheses[]
communication_profile[]
boundaries[]
agreements[]
open_uncertainties[]
active_misunderstandings[]
```

每项都携带：

```text
owner_module
source_ids
valid_from
valid_to
confidence
epistemic_kind
```

Snapshot 是一次认知周期的视图，不长期保存为新的真值来源。
允许短期缓存，但必须带完整 `revision_set`、TTL 和 context scope；
缓存不能被 Memory 检索，也不能作为后续 proposal 的证据来源。

## 4. 用户命题的区别

以下内容必须分别表示：

```text
用户说“我很平静”
  explicit_expression

用户现在很平静
  inferred_user_state

用户相信项目会失败
  user_belief

项目会失败
  world_prediction
```

前一条不能自动证明后一条。用户信念和公共世界事实属于不同知识空间。

## 5. Belief-about-Belief

早空可以形成有限的一阶心智模型：

```text
user_believes(claim)
user_knows(claim)
user_is_uncertain_about(claim)
user_expects(outcome)
user_intends(action)
```

首版不递归建模“用户认为早空认为用户……”。超过一阶的必要信息放在
Conversation 的 common ground 或 misunderstanding 中，避免推理爆炸。

## 6. AffectHypothesis

```text
hypothesis_id
user_entity_id
state_distribution
trigger_evidence
alternative_hypotheses
confidence
valid_until
appraisal_id
```

短期情绪推断必须过期。语音低沉、回复变短或未回应都只能提供弱线索；
用户明确表达具有更高权重，但仍只证明其表达。

高影响行为不能仅由低置信 AffectHypothesis 触发。

## 7. UserGoalView

```text
goal_id
explicitness
status
priority_inferred
deadline
constraints
support_preference
confidence
```

区分：

- 用户明确要求早空参与的目标。
- 用户提到但未请求帮助的目标。
- 早空推测用户可能有的目标。

只有第一类自动进入协作候选；其他需要合适时机询问。

## 8. CommunicationProfile

由三类来源组合：

```text
explicit_preferences   Memory Assertion
relationship_agreements Relationship
learned_strategies     Reflection/Learning
```

字段：

```text
advice_style
question_tolerance
directness
verbosity
humor
comfort_style
reminder_style
sensitive_topics
channel_preferences
context_conditions
```

沟通偏好有情境条件。例如工作问题喜欢直接，情绪问题希望先听。
一次反馈不能全局修改所有情境。

## 9. Misunderstanding

误解来源：

- 指代或实体解析错误。
- speech act 判断错误。
- 把用户信念当成世界事实。
- 把推断当明确表达。
- 使用了过时偏好。
- 用户纠正、拒绝或重复解释。

```text
misunderstanding_id
conversation_id
trigger_turn
interpreted_claims
user_correction_ids
affected_outputs
repair_requirements
status
```

状态：

```text
suspected
-> clarification_needed
-> clarified
-> interpretation_corrected
-> affected_state_revised
-> repair_verified
-> closed
```

Conversation 拥有该状态。事实纠正提交 Memory，重新评价提交 Appraisal，
关系影响提交 Relationship，不能由 UserModel 一次写完。

## 10. Perspective Taking

决策前可以生成用户视角候选：

```text
How might the user interpret this?
What information do they have?
What burden will this create?
What alternatives fit current preferences?
```

至少包含：

- 当前最佳解释。
- 一个合理替代解释。
- 关键未知。

Perspective simulation 属于 hypothetical，不成为用户事实。

## 11. 更新规则

- 明确事实：Memory owner 流程。
- 短期推断：Appraisal owner，有效期。
- 沟通策略：后续 outcome 验证后由 Reflection 更新。
- 用户目标：明确请求或用户确认后由 Goals 更新。
- 误解：完成修复后才关闭。

禁止链路：

```text
Relationship -> UserFact -> Appraisal -> Relationship
```

正确链路：

```text
Evidence
-> 各 owner 独立 proposal
-> CognitiveRuntime 原子提交
-> 下一周期构建新 UserSnapshot
```

## 12. API

```text
build_user_snapshot(context, as_of)
propose_owner_updates(evidence_ids) -> TypedOwnerProposals
infer_user_belief(event, context)
infer_user_goal(event, context)
get_communication_profile(context)
detect_misunderstanding(turn, snapshot)
explain_snapshot_item(item_id)
invalidate_snapshot(revision_change)
```

## 13. 失败模式

- 建一个 UserModel 表，复制所有事实和关系状态。
- 把用户语气模型输出当真实情绪。
- 将用户信念当世界事实。
- 因为过去喜欢某种回应，所有情境都固定使用。
- 自动推断人格类型并永久保存。
- 一次误解只改回复，不修正相关状态。

## 14. 首版

- facts、beliefs、goals、affect hypotheses、communication profile。
- 一阶用户信念模型。
- misunderstanding 状态机。
- UserSnapshot 来源解释。
- Perspective taking 的最佳/替代/未知三项。

## 15. 验收

- “我没事”不会直接写成“用户情绪平静”。
- 用户说“我觉得项目会失败”不会改写公共世界事实。
- 工作和情绪场景使用不同沟通偏好。
- 用户纠正理解后，旧快照失效，相关 owner 状态分别修正。
- 每个 Snapshot 项目都能显示来源、owner、有效期和置信度。
