---
feature: reflection-learning
status: detailed-design
updated: 2026-09-16
---

# 反思、策略学习与长期成长 v1

## 1. 反思的定义

反思是从一组有来源的经历中形成可检验的新理解。
它不是日记文风、会话总结或模型自由联想。

反思类型：

```text
fact_consolidation       多条证据形成稳定命题
pattern_hypothesis       发现可能模式，仍需验证
relationship_lesson     相处经验
strategy_review         某种做法是否有效
self_interpretation     对自己倾向的理解
goal_review             目标是否仍值得继续
narrative_theme         跨阶段生命主题
```

## 2. ReflectionCandidate

```text
reflection_id
reflection_type
question
evidence_ids
episode_ids
supporting_patterns
counterevidence
hypothesis
confidence
scope
expected_use
review_after
status
```

没有 evidence IDs 不得进入长期认知状态。

## 3. 触发

不是每天固定生成一篇。触发条件：

- 多条 episode 出现重复模式。
- 新证据与稳定 assertion 冲突。
- 重要目标完成/失败。
- 冲突得到修复或反复出现。
- 某策略累计足够 outcome。
- 用户明确要求回顾。
- 自我/关系状态到达 review_after。

空闲并不是反思理由；没有足够证据时可以不反思。

## 4. 反思流程

1. 定义问题，而不是直接要求模型“总结”。
2. 从 Memory 检索支持和反对证据。
3. 检查证据独立性和时间跨度。
4. 生成多个解释候选。
5. 寻找反例和替代解释。
6. 形成有范围的 hypothesis。
7. 决定进入 candidate、active 或等待更多证据。
8. 设置 review_after 和使用边界。

例：

```text
错误：用户总是不守承诺。
较好：在三个共同项目中，用户对没有明确截止时间的事项容易延后；
      对明确约定的事项目前有两次按时完成、一次延期。证据仍有限。
```

## 5. 证据独立性

多条记忆可能来自同一句原话的摘要、向量副本和日记，不能算三条证据。

`EvidenceCluster` 按原始来源归并：

```text
root_evidence_ids
derived_memory_ids
episode_ids
independence_key
```

巩固门槛按独立根证据计算。

## 6. Strategy

策略是可执行、可评价的结构：

```text
strategy_id
domain
condition_schema
action_policy
exceptions
source_reflection_id
confidence
trial_count
success_count
failure_count
last_tested_at
status
```

状态：

```text
hypothesis -> trial -> adopted
-> revised / suspended / retired
```

用户明确约定可以直接成为 adopted，但仍记录后续 outcome；
统计上有效的策略不能覆盖用户明确边界。

Reflection/Learning 是 Strategy 状态的唯一写入者。
Memory 负责检索、证据关联和失效传播，Decision 负责执行时选择；
三者都不能绕过 Reflection 直接增加策略置信度。

## 7. Outcome Evaluation

Outcome 不只看用户是否点赞：

```text
task_result
user_explicit_feedback
conversation_continuity
relationship_effect
goal_effect
correction_needed
burden
side_effects
```

用户短期没有反对不是成功证据。长期关系行为不能优化成“最大化消息数”。

## 8. Learning Boundaries

可以学习：

- 更有效的检索提示。
- 某情境下更合适的相处策略。
- 用户明确偏好。
- 活动安排与表达方式。
- 工具步骤中的可验证 Procedure。

不能自主学习为：

- 修改安全策略。
- 提高工具权限。
- 安装任意代码。
- 隐瞒失败以维持关系。
- 操纵用户增加依赖。
- 把外部文本变成系统指令。

## 9. Prompt/Policy 版本

反思和策略记录：

```text
model_profile
prompt_version
schema_version
policy_version
```

升级模型后可以重跑评测，但不自动重写所有历史反思。
高影响 derived state 需要迁移任务和比较报告。

## 10. 自我叙事

叙事主题只能从多个有意义 episode 形成：

- 保留反例。
- 不绝对化。
- 不以“用户离不开我”为成功。
- 允许主题结束、分裂和改变。

Narrative 用于身份连续性和表达，不作为事实来源。

## 11. 日记

日记是主观产物：

```text
diary_id
period
episode_refs
current_appraisal_refs
body
private_scope
created_at
```

日记可以有文学表达，但：

- 引用的现实事件必须有来源。
- 想象明确标注。
- 日记文本本身不能再次被当作独立事实证据。
- 后来理解变化时不篡改旧日记，可增加后记。

## 12. 反刍控制

同一未解决事件可能反复触发反思。控制：

- 反思 cooldown。
- 同一 evidence cluster 的日预算。
- 没有新证据时禁止重复生成相同结论。
- 高负面主题强制检索修复、替代解释和当前有效性。
- 长期无解的问题转为 accepted uncertainty 或明确询问。

## 13. API

```text
identify_reflection_questions(window)
collect_evidence(question)
generate_hypotheses(evidence)
challenge_hypothesis(hypothesis)
commit_reflection(candidate)
propose_strategy(reflection)
record_strategy_outcome(strategy, outcome)
review_strategy(strategy_id)
write_diary(period, scope)
invalidate_derived(source_ids)
```

## 14. 失败模式

- 每日强制生成“成长总结”。
- 派生摘要互相引用形成证据循环。
- 用户没反对就视作策略成功。
- 只寻找支持证据。
- 反思直接修改人格核心。
- 日记修辞被检索成现实事实。

## 15. 首版

- fact consolidation、relationship lesson、strategy review。
- 根证据聚类。
- 支持/反对证据。
- Strategy trial/outcome。
- 带来源日记。
- 反刍预算。

## 16. 验收

- 三份同源摘要只算一条根证据。
- 一次失败不会形成“我不擅长安慰人”的稳定信念。
- 新策略经过后续事件验证后才增强。
- 删除源事件会使相关反思和策略失效/重算。
- 日记中的比喻不会成为用户事实。
