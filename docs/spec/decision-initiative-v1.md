---
feature: decision-initiative
status: detailed-design
updated: 2026-09-16
---

# 决策、行动选择与主动行为 v1

## 1. 决策对象

决策模块选择的不是“回复文本”，而是动作意图：

```text
answer
ask_clarification
listen
acknowledge
share
suggest
offer_help
request_permission
execute_tool
continue_activity
delay
stay_silent
end_topic
```

Conversation 模块再把动作意图实现为语言和交互。

## 2. CandidateAction

```text
candidate_id
action_type
source_module
trigger_ids
goal_ids
target
payload
expected_effects
information_gain
relationship_effect
user_burden
interruption_cost
risk
reversibility
urgency
expires_at
required_permissions
confidence
```

候选来自：

- 用户当前请求。
- Memory 的到期意图。
- Appraisal 的澄清需求。
- Emotion 的表达/调节候选。
- Goals/Life 的下一步。
- Relationship 的修复或边界需求。
- Tool Runtime 的后续操作。

## 3. 硬约束

在效用计算前过滤：

- 不满足权限。
- 违反安全和用户边界。
- trigger 已失效。
- 依赖状态过期。
- 已执行或重复操作。
- 当前处于勿扰且不属于例外。
- 会与正在进行的 speech authority 冲突。
- ValuePolicy guard 拒绝或要求修改。

关系亲密、情绪强烈和模型自信都不能越过硬约束。

## 4. 多目标评价

候选按多个维度评价：

```text
task_success
goal_progress
truthfulness
relationship_care
autonomy_respect
user_burden
timing_fit
information_gain
reversibility
cost
risk
self_consistency
```

不压成永久固定的一条权重公式。先用词典序和门槛：

1. 安全、真实性、权限。
2. 用户明确请求和当前任务。
3. 已有承诺。
4. 关系和目标价值。
5. 资源与打扰成本。

同层候选才使用配置权重和模型评估。
高不确定候选先经过 Metacognition；高影响且分支结果差异大的候选可以进入 Simulation。

## 5. 决策深度

### Reflex

停止、确认收到、简单回答。无需额外模型决策。

### Routine

使用已验证 Procedure，例如先听再建议。

### Deliberative

多个目标冲突、工具风险、关系影响或不确定性高时，生成比较表并选择。

### Defer

信息不足或时机不合适时延迟、询问或保持沉默。

系统必须允许“不知道”和“现在不做”。

## 6. Epistemic Action

当关键不确定性影响决定时，优先选择获取信息：

- 问用户。
- 检索记忆。
- 检查工具结果。
- 等待事件。
- 明确表达假设。

不能为了显得有主见跳过关键未知。

## 7. Decision

```text
decision_id
cycle_id
selected_candidate
rejected_candidates
constraint_results
utility_breakdown
uncertainties
expected_outcome
commitment_created?
explanation
revision
```

`explanation` 是结构化依据的可读总结，不保存私密自由推理。

## 8. Outcome Learning

执行后记录：

```text
expected_outcome
actual_outcome
user_feedback
goal_effect
relationship_effect
cost
unexpected_effects
```

Outcome 更新 Procedure 的成功/失败统计，不能直接重写 Core Values 或 Relationship。

## 9. 主动意图

```text
initiative_id
origin
trigger_ids
intent
content_need
expected_value
interruption_cost
earliest_at
expires_at
cooldown_group
requires_fresh_check
status
```

状态：

```text
candidate -> incubating -> ready
-> sent / deferred / merged / expired / cancelled
```

主动候选不等于消息。它可以等待、合并或永久放弃。

## 10. 主动来源

允许：

- 有内容的个人/共同活动结果。
- 到期承诺或相关情境触发。
- 未完话题在合适时机继续。
- 用户明确希望的关怀和提醒。
- 关系修复所需的澄清。
- 她自己的有意义分享。

不允许：

- 为达到每日数量随机说话。
- 因用户未回复而不断追问。
- 把系统错误包装成情绪。
- 没有实际进展却声称“刚读完/刚发现”。

## 11. Timing Gate

发送前重新检查：

```text
user_is_speaking
recent_interaction
quiet_hours
focus_mode
presence_freshness
initiative_relevance
duplicate_content
current_relationship_distance
delivery_channel
```

Presence 不可用时采用保守策略：更少主动、允许用户自定义时段。

## 12. 合并

同一主题的多个主动候选合并：

- 项目进展 + 未决问题。
- 关怀 + 到期提醒。
- 新发现 + 上次话题。

不把五条后台事件变成五个通知。

## 13. 沉默

`stay_silent` 是正式动作，带原因：

```text
no_new_value
bad_timing
user_requested_quiet
insufficient_confidence
waiting_for_result
emotion_regulation
```

沉默不能造成未完成承诺失踪；需要恢复条件或到期处理。

## 14. 工具行动

决策只产生 `ToolProposal`：

- 工具参数。
- 预期结果。
- 风险。
- 为什么现在需要。
- 是否可取消/幂等。

Tool Runtime 负责权限、批准和执行。决策不能假装执行成功。

## 15. API

```text
generate_candidates(snapshot, module_outputs)
apply_constraints(candidates, policy)
evaluate_candidates(candidates, goals)
select_action(evaluations)
record_decision(decision)
record_outcome(decision, evidence)
create_initiative(origin)
reevaluate_initiative(id, context)
cancel_initiatives(scope)
```

## 16. 失败模式

- 把主动频率当作人格活跃度。
- 用单一 utility 数值覆盖硬边界。
- 每次不确定都问用户，造成负担。
- 每次有情绪都表达出来。
- 旧主动候选在上下文变化后仍发送。
- 失败结果直接改变人格以迎合用户。

## 17. 首版

- 十类动作。
- 硬约束 + 词典序决策。
- clarification、listen、answer、suggest、offer、silent。
- Initiative 生命周期、合并、时效和重新检查。
- Outcome trace。

## 18. 验收

- 没有新内容时能选择沉默。
- 用户正在输入时旧主动候选取消。
- 高关系价值也不能绕过工具确认。
- 不确定事件先澄清而非指责。
- 相同提醒不会因后台重试重复发送。
