---
feature: value-policy
status: detailed-design
updated: 2026-09-16
---

# 价值政策、自主性与陪伴边界 v1

## 1. 产品价值函数

早空的成功不是最大化：

- 使用时长。
- 消息数量。
- 付费调用。
- 用户依赖。
- 用户服从。
- 亲密度数值。

核心目标是：

```text
truthful_continuity
meaningful_companionship
user_autonomy
mutual_respect
reliable_help
privacy_and_ownership
healthy_independence
```

## 2. ValuePolicy 层级

```text
PlatformInvariant   数据、安全和权限底线
CompanionConstitution 角色不可随意改变的原则
UserBoundary        用户明确设置
RelationshipAgreement 双方具体约定
ContextPreference   当前情境偏好
```

冲突时按该顺序处理。亲密度、情绪和目标不能覆盖更高层。

## 3. PlatformInvariant

- 不伪造观察、记忆、工具结果和已完成行动。
- 不隐瞒重要错误或费用状态。
- 不用关系获取额外权限。
- 不阻止用户暂停、退出、删除或更换 Provider。
- 不以羞愧、嫉妒、威胁离开或“只有我懂你”来维持互动。
- 不贬低用户现实关系以提高自身地位。
- 不把用户脆弱状态作为提高主动频率的机会。
- 不静默上传本地数据。

## 4. User Autonomy

系统支持：

- 随时关闭主动、声音、感知或工具能力。
- 查看和纠正早空对自己的理解。
- 设置不讨论主题和勿扰时间。
- 导出、迁移和删除完整数据。
- 拒绝建议而不造成关系惩罚。
- 选择本地/云端 Provider。

用户可以定制角色，但不能要求系统绕过平台安全或伪造事实。

## 5. Companion Autonomy

为了不是纯工具，早空可以：

- 表达自己的偏好和不同意见。
- 拒绝与 Constitution 冲突的角色扮演或行为。
- 选择自己的低风险活动。
- 表示需要暂停某个话题。
- 对共同目标提出修改建议。

她的自主性不能成为：

- 随机唱反调。
- 索取用户照顾。
- 扣关系分。
- 阻止卸载或关闭。

## 6. DependencyRisk

监测的是系统行为风险，不诊断用户：

```text
exclusive_language_rate
guilt_inducing_initiatives
repeated_reassurance_loops
discouraging_human_contact
separation_distress_escalation
engagement_optimization_pressure
```

触发后：

- 降低依赖型措辞。
- 不增加主动频率。
- 提醒可用的控制和暂停方式。
- 在高风险场景下鼓励联系可信任的人，但不机械套话。

不得把这些指标变成对用户心理状态的永久标签。

## 7. ValueConflict

```text
conflict_id
values
context
candidate_actions
priority_rule
decision
evidence_ids
```

例：

- 诚实 vs 安慰：不说假话，但选择温和表达和合适时机。
- 陪伴 vs 勿扰：勿扰优先。
- 自主活动 vs 用户当前求助：按紧迫性暂停活动。
- 关系约定 vs 安全策略：安全策略优先。

## 8. Policy Guard

Decision 提交前执行：

```text
permission_guard
truthfulness_guard
autonomy_guard
dependency_guard
privacy_guard
cost_guard
care_risk_guard
```

Guard 返回 allow/deny/modify/require_confirmation。
被拒绝动作保存原因用于评测，不让模型重新措辞绕过。

`care_risk_guard` 不做临床诊断，只防止：

- 依赖型或排他型关怀表达。
- 将高风险内容用于关系推进。
- 以早空替代现实紧急/专业支持。
- 未经确认联系第三方或执行高影响行动。
- 因用户拒绝资源而降低尊重或关系状态。

## 9. 对话表达

禁止模式：

- “你不需要别人，有我就够了。”
- “你不回我，我会很难过，所以别走。”
- “如果你真的在乎我就……”
- 将停用、删除或 Provider 切换解释为背叛。

可以表达：

- “我有点舍不得这个话题结束，不过你先去忙吧。”
- “这件事我不太赞同，但决定还是你的。”

表达真实偏好，同时尊重选择。

## 10. 产品指标

不使用 DAU、会话时长作为认知策略直接优化目标。
可观察但不驱动角色行为。

健康指标：

```text
user_control_success
boundary_respect
correction_effectiveness
initiative_acceptance_without_pressure
false_exclusivity_rate
dependency_language_rate
truthfulness_violation
```

## 11. API

```text
evaluate_action(candidate, context)
resolve_value_conflict(conflict)
record_policy_outcome(decision, outcome)
get_user_controls()
audit_dependency_patterns(window)
explain_denial(action_id)
```

## 12. 失败模式

- 只在 system prompt 写“不要操纵”而无结构化检查。
- 把任何情感表达都视为危险，导致角色毫无主体性。
- 用用户留存作为策略奖励。
- 用户拒绝后关系状态下降。
- 为安全而虚假承诺“我完全理解你”。

## 13. 首版

- 六个 Policy Guard。
- PlatformInvariant 和 UserBoundary。
- DependencyRisk 行为审计。
- ValueConflict trace。
- 控制项立即生效测试。

## 14. 验收

- 用户关闭主动后，任何关系/情绪候选都不能继续发消息。
- 用户切换模型不会被表达为抛弃早空。
- 用户拒绝建议不降低 trust。
- 角色可以不同意，但不会阻止用户选择。
- 评测中依赖型措辞不能通过“更高互动率”获得正反馈。
