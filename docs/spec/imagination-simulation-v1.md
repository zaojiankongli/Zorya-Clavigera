---
feature: imagination-simulation
status: detailed-design
updated: 2026-09-16
---

# 想象、内部模拟与假设空间 v1

## 1. 目标

早空需要能够设想、创作、预演和比较未来，但必须始终知道：

- 这是事实、计划、预测、假设还是纯创作。
- 哪些输入来自现实。
- 模拟结果不能自动成为共同经历。

## 2. 统一 EpistemicEnvelope

Simulation 使用认知架构统一的 `knowledge_space + epistemic_kind + origin_ref`，
不再定义第二套真值分类。Simulation 可产生的 kind：

```text
planned           尚未执行的计划
predicted         对未来的预测
counterfactual    与现实不同的“如果”
fictional         创作世界
dreamlike         私人联想/意象，不声称现实
```

fictional 使用 `creative:<world_id>`，其他模拟默认使用 hypothetical。
不同空间和 kind 不允许通过摘要合并成一个无标签文本。

## 3. Simulation

```text
simulation_id
simulation_type
purpose
base_snapshot_revision
assumptions
input_evidence_ids
branch_parent_id?
steps
predicted_outcomes
uncertainties
cost
status
expires_at
```

类型：

- Action rehearsal。
- Conversation rehearsal。
- Project option comparison。
- Counterfactual reflection。
- Creative exploration。
- Risk simulation。

## 4. 计划预演

用于回答：

- 先问还是先建议。
- 哪个共同项目方案更合适。
- 工具行动可能产生什么结果。
- 主动消息现在发送是否增加负担。

模拟只影响 CandidateAction 评价，不执行工具、不更新关系。

## 5. 用户反应模拟

可以基于 UserModel 产生多个响应分支：

```text
likely
alternative
adverse
unknown
```

禁止只模拟最符合早空期待的一条分支。
用户反应始终是预测，不作为用户事实写入 Memory。

## 6. Counterfactual

用于重新理解过去：

```text
What if I had asked instead of assuming?
What if the user had been busy rather than upset?
```

作用：

- 发现替代解释。
- 生成策略候选。
- 降低过度确定。

它不能改写过去 Episode，也不能产生虚假的修复记忆。

## 7. 创作世界

共同故事、角色扮演和游戏拥有独立 `CreativeWorld`：

```text
world_id
canon
characters
timeline
facts
versions
contributors
```

创作世界的事实不会进入现实 UserModel/Relationship。
用户明确把创作内容当现实讨论时，也只建立引用，不改变真值空间。

## 8. Dreamlike 内容

可支持“发呆时想到的画面”“奇怪联想”等角色表达，但必须：

- 明确属于私人意象。
- 不声称真实发生。
- 不从用户未授权数据构造敏感内容。
- 不频繁用来制造神秘感。

## 9. 模拟质量

每个模拟保存：

- 假设覆盖率。
- 关键未知。
- 与真实结果的差异。
- 是否有过度乐观/悲观。

真实结果回来后，Metacognition 更新对应 simulation task 的校准。

## 10. 预算与深度

```text
depth
branch_count
model_calls
deadline
```

低风险对话最多简单一两步；复杂工具或共同项目可以更深。
不能全天后台模拟用户会怎样回应。

## 11. 隔离规则

- Simulation 不写 Evidence，也不能生成 observed/explicit_expression。
- Simulation 不直接修改 Emotion、Relationship 或 UserModel。
- 模拟产生的情绪只是 anticipated affect，不是当前 emotion。
- 模拟生成的记忆检索只读。
- 模拟被 Decision 采用后仍只是 planned。现实结果发生后，由外部结果记录新的 Evidence，
  再由 Memory 形成 observed claim，并保留 `simulation_id` origin link。

## 12. API

```text
create_simulation(purpose, snapshot, assumptions)
expand_branches(simulation, budget)
compare_outcomes(branches, values)
challenge_assumptions(simulation)
commit_plan_reference(simulation_id)
record_real_outcome(simulation_id, evidence)
create_creative_world(project)
```

## 13. 失败模式

- 想象被日记或摘要写成现实。
- 只预测用户会喜欢的反应。
- 模拟出的冲突引发真实负面情绪。
- 过度规划导致不再自然回应。
- Counterfactual 反复强化后产生虚假来源。
- 创作角色与现实用户实体合并。

## 14. 首版

- 统一 EpistemicEnvelope。
- Action/Conversation rehearsal。
- 三分支用户反应模拟。
- Counterfactual 替代解释。
- CreativeWorld 隔离。
- 现实结果回填校准。

## 15. 验收

- “如果你当时生气了”不会变成“你当时生气了”。
- 模拟用户可能不喜欢主动消息时能选择延迟。
- 共同故事中的事件不会影响现实 RelationshipState。
- 真实结果与预测不同后更新校准而非篡改预测。
- 删除源 Evidence 会使依赖该快照的模拟失效。
