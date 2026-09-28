---
feature: cognitive-runtime
status: detailed-design
updated: 2026-09-17
---

# 认知运行时与状态协调 v1

## 1. 职责

`CognitiveRuntime` 不是新的 Agent 框架，而是保证所有认知模块面对同一事实、
同一 revision 和同一行为结果的本地协调层。

它负责：

- 接收并排序 EvidenceEvent。
- 建立一次认知周期的一致快照。
- 调度注意、记忆、评价、情绪、目标、关系和决策模块。
- 收集模块 proposal，检查依赖、冲突、权限和时效。
- 原子提交允许的状态变化。
- 将最终行为及结果重新记录为 Evidence。

它不负责：

- 自己判断事件意义。
- 自己生成回复。
- 替代 SQLite、任务调度或模型 Provider。
- 允许模块绕过协调器互相改表。

## 2. 三种循环

### 2.1 Reactive Cycle

用于用户消息、打断、工具结果和高优先级系统事件。

```text
record evidence
-> snapshot
-> attention
-> mandatory memory
-> appraisal
-> affect/goals/relationship views
-> retrieve relevant memory
-> re-appraise if needed
-> decision
-> response/action
-> result evidence
```

目标是低延迟。慢速反思、索引更新和人格归纳不能阻塞该循环。

### 2.2 Deliberative Cycle

用于复杂问题、共同项目推进、计划和需要工具的任务。

可以多步运行，但每一步有 checkpoint：

```text
understand -> clarify -> plan -> request permission -> act -> verify -> respond
```

新的用户输入可以打断。恢复前必须比较 `context_revision`，不能在旧状态上继续。

### 2.3 Background Cycle

用于 episode 关闭、巩固、活动推进、主动候选、索引和质量审计。
后台任务只能产生 proposal 或派生索引，不能直接发送消息或执行高风险工具。

## 3. CognitiveCycle

```text
cycle_id
trigger_event_ids
cycle_type
priority
started_at
snapshot_revision
context_revision
active_goal_ids
status
cancellation_generation
budget
```

状态：

```text
queued -> snapshotting -> evaluating -> deciding
-> awaiting_external / acting / completed
-> cancelled / stale / failed
```

每个用户 turn 只有一个拥有发言权的 cycle。后台 cycle 可以并行读取，
但不能直接占用 speech authority。

## 4. Snapshot

一次 cycle 使用不可变 `CognitiveSnapshot`：

```text
identity_revision
relationship_revision
affect_revision
goal_revision
memory_revision
activity_revision
permission_revision
current_time
active_session
working_context
```

LLM 调用期间不持有数据库事务。模块基于 snapshot 产生 proposal；
提交时使用 compare-and-swap 检查所依赖的 revision。

## 5. Proposal Graph

proposal 声明：

```text
proposal_id
module
read_revisions
evidence_ids
change_set
depends_on
conflicts_with
confidence
priority
expires_at
recompute_policy
```

协调器先构建依赖图，再按规则处理：

- 证据不存在或已删除：拒绝。
- revision 过期：重算或丢弃。
- 两个 proposal 修改同一互斥字段：按模块所有权处理，不能最后写入者获胜。
- 主观 proposal 不能修改 Evidence。
- 所有 claim/proposal 必须通过 EpistemicEnvelope 合法迁移检查。
- hypothetical/creative 内容没有现实结果 Evidence 时不能进入 observed。
- 工具和外部行动 proposal 必须经过 Policy/Approval。
- 删除和权限收紧优先于生成、主动和后台学习。

## 6. 模块所有权

| 状态 | 唯一拥有者 |
|---|---|
| Evidence | Evidence Store |
| Entity ID/Alias/Mention Resolution | Entity Registry |
| 工作上下文 | Attention/Context |
| Assertion/Episode/Prospective Intention | Memory |
| Appraisal | Appraisal |
| Emotion/Mood | Affect |
| Identity/Self Narrative | Self |
| Relationship State | Relationship |
| Goal/Activity | Goals/Life |
| Decision/Initiative | Decision |
| Learned Strategy/Reflection | Reflection/Learning |
| Tool Operation | Tool Runtime |
| Calibration/Error Profile | Metacognition |
| Simulation/Epistemic Envelope | Imagination/Simulation |
| Platform/User Value Guards | Value Policy |
| Desired Body Presentation | Embodiment |
| Observed Window State/Primary View Lease | Tauri Shell |
| JointAttention/CoPresence Session | Joint Interaction |
| TemporalContext/Ritual Lifecycle | Temporal Continuity |
| Capability Descriptor | Tool Runtime |
| Skill Lifecycle | Reflection/Learning |
| Competence Calibration | Metacognition |
| Onboarding/Recalibration State | Mutual Formation |
| Care Plan/Follow-up | Care Coordinator |
| Lineage/Instance/Branch State | Instance Continuity |
| Private Inner-Life Item | Inner Life |
| Shared Culture/Play State | Shared Culture |
| World Interest/Viewpoint | World Learning |
| Identity Evolution Proposal | Self/Identity |

UserModel 没有新的长期真值所有权；它只组合 owner state 生成 Snapshot。

其他模块只能提交建议或引用，不直接改写。

## 7. 事件顺序与时间

每个事件同时记录：

- `event_time`：事件实际发生时间。
- `observed_at`：系统观察时间。
- `committed_at`：写入时间。
- `sequence`：本设备单调序号。

迟到事件可以更新历史理解，但不能假装当时就知道。`event_time` 决定声明描述的
领域时间；当一条旧事件晚于较新事件才提交时，它进入历史，不反向覆盖较新的当前状态。
`observed_at` / `committed_at` / 本地 `sequence` 保留系统何时获知与提交的顺序，
并继续作为重放、遗忘栅栏和事务冲突检查的权威。跨设备以后需要独立同步设计。

## 8. 优先级与抢占

优先级从高到低：

1. 用户停止、隐私撤回、权限变化。
2. 用户当前输入和语音打断。
3. 正在等待确认的前台任务。
4. 工具结果和共同活动结果。
5. 到期承诺和必要提醒。
6. 普通主动候选。
7. 反思、巩固、索引和维护。

高优先级事件递增 cancellation generation。旧生成、TTS 和主动消息在提交前检查 generation。

## 9. 预算

一次 cycle 的预算包含：

```text
deadline
model_calls
tool_calls
retrieval_candidates
context_tokens
background_cost
```

超预算时按以下顺序降级：

- 停止非必要扩展检索。
- 使用已有结构化状态，不生成新反思。
- 延迟后台任务。
- 返回简短但诚实的前台结果。

不能以修改角色心情或关系来伪装预算耗尽。

## 10. Explain Trace

每个最终行为保存紧凑决策链：

```text
trigger evidence
attention selection
memory IDs used
appraisals used
active goals
candidate actions
constraints/rejections
selected action
outcome
```

内部自由推理不作为权威解释。结构化 trace 用于调试和“为什么你会这么做”的可解释视图。

## 11. 故障

- 模型超时：保留 evidence，放弃未提交解释。
- 模块失败：按能力降级，不提交半个状态变化。
- Core 崩溃：恢复 committed evidence 和 operation 状态；不恢复内存里的未提交 proposal。
- 重复事件：由 idempotency key 去重。
- 长时间外部任务：转为 durable operation，cycle 结束；结果回来后开启新 cycle。
- 死循环：每 cycle 限制重新评价次数和模块调用次数。

## 12. API

```text
submit_event(event) -> event_id
start_cycle(trigger, type, priority) -> cycle_id
snapshot(cycle_id) -> CognitiveSnapshot
submit_proposals(cycle_id, proposals)
resolve(cycle_id) -> CommitPlan
commit(cycle_id, plan) -> new_revision
cancel(scope, reason)
explain(cycle_id) -> DecisionTrace
```

## 13. 首版

先实现：

- Evidence 记录与全局 revision。
- Reactive cycle。
- 模块 proposal/ownership。
- CAS 提交和取消 generation。
- 决策 trace。
- 后台任务只能产生 proposal 的规则。

暂不实现跨设备一致性、分布式事务或通用工作流语言。

## 14. 验收

- 用户打断时旧回复、工具提议和 TTS 均不能继续提交。
- 后台关系 proposal 过期后不会覆盖刚发生的修复事件。
- 删除记忆与正在生成的回复竞争时，删除获胜并刷新上下文。
- 模块失败不会留下只改情绪、没记事件的半状态。
- 同一事件重复投递不会重复改变关系或触发提醒。
