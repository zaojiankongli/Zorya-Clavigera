---
feature: cognitive-architecture
status: detailed-design
updated: 2026-09-17
---

# 早空认知架构 v1

## 1. 为什么需要单独的认知架构

基础设施架构回答“进程、数据库、模型和 UI 怎么连接”，不能回答：

- 为什么一件事会被她记住，另一件不会。
- 同一件事为什么既美好又令人受伤。
- 一次经历如何改变关系、看法和未来行为。
- 她为什么在某个时刻想起一件旧事。
- 她怎样忘记细节、保留意义，又不篡改真实来源。
- 她怎样从多次经历形成习惯、期待和自己的叙事。

因此认知系统作为独立领域层存在。它借鉴人类记忆和认知机制，
但目标是产生可解释、可验证的长期连续性，不宣称复刻大脑或创造意识。

## 2. 核心原则

1. **模型不是角色。** 模型负责解释、联想和生成候选，领域状态定义早空是谁。
2. **证据与体验分离。** 发生过什么、她怎样理解、她现在怎样看，是不同对象。
3. **没有单一好坏值。** 事件有多视角效价、唤醒、目标关系、信任影响和意义。
4. **状态变化必须有来源。** 无来源的生成文本不能成为用户事实或共同经历。
5. **遗忘不等于删除。** 可访问性下降、主动抑制、归档、用户删除有不同语义。
6. **回忆是重构，但证据不可重写。** 新理解建立新版本和关系边。
7. **认知资源有上限。** 工作记忆、后台反思、主动行为和模型预算都受约束。
8. **每个模块可单独评测。** “整体感觉像人”不能替代可重复的行为场景。

## 3. 模块图

```text
Input / Time / Tool Result / Internal Activity
                    |
                    v
             Perception & Evidence
                    |
                    v
          Entity / World Resolution
                    |
                    v
          Attention / Working Context
             |                 |
             v                 v
          Appraisal <------ Memory Recall
             |
      +------+-------+
      v              v
 Emotion/Mood    Goals/Needs
      |              |
      +-------+------+
              v
       Self & Relationship Model
              |
              v
      User Model / Metacognition
              |
              v
   Simulation -> Decision / Initiative
                        |
                        v
                  Value Policy
              |
              v
      Conversation / Action / Silence
              |
       +------+------+
       v             v
 Embodiment     Joint Activity
       |             |
       +------+------+
              v
       Outcome and New Evidence

Slow loop:
Evidence -> Memory Consolidation -> Beliefs/Themes/Procedures
        -> Identity/Relationship updates -> Future appraisal
        -> Temporal chapters / rituals / competence
```

各模块不直接任意修改别的模块。它们产生带来源和预期 revision 的候选变化，
由 `CognitiveStateCoordinator` 在短事务中检查并提交。

跨模块共同使用一条信息时，区分：

- **Owner state**：唯一模块可以写入的当前状态。
- **Evidence/link**：Memory 保存的来源和关系。
- **Projection**：为检索或 UI 生成的可重建视图。
- **Proposal**：其他模块提出、等待 owner 接受的候选。

禁止因为 SQLite 表在同一个文件里，就让多个模块直接更新同一语义状态。

## 4. 共享对象

### 4.1 EvidenceEvent

表示可以确认“系统观察到了什么”，不包含未经区分的解释。

```text
event_id
event_type
event_time
observed_at
source_kind        user_message / assistant_message / tool / system / external
source_ref
actor_ids
payload
evidence_spans
privacy_scope
reliability
context_revision
```

用户说“我没事”是一个可靠的“用户曾这样表达”的证据，
但不是“用户真实情绪一定没事”的证据。外部资料、模型推断和虚拟生活事件分别标记。

### 4.2 CognitiveProposal

```text
proposal_id
module
based_on_event_ids
read_state_revision
proposed_changes
reason
confidence
expires_at
```

提交时发现状态已经变化，必须重算或放弃，不能用旧理解覆盖新状态。

### 4.3 SubjectiveAppraisal

对一个事件从某个视角进行解释：

```text
perspective        companion / inferred_user / relationship
valence
arousal
goal_congruence
agency
controllability
certainty
novelty
social_meaning
relationship_impact
unresolvedness
meaning
```

同一事件可有多个 appraisal，且后来可以发生变化。

### 4.4 EpistemicEnvelope

所有跨 Memory、Entity、UserModel、Simulation 和 Conversation 的命题统一使用：

```text
knowledge_space
epistemic_kind
origin_ref
source_ids
valid_from
valid_to
confidence
```

`knowledge_space`：

```text
public_world
user_private
shared_private
companion_private
hypothetical
creative:<world_id>
```

`epistemic_kind`：

```text
observed
explicit_expression
external
inferred
planned
predicted
counterfactual
fictional
dreamlike
```

唯一合法迁移：

- `observed` / `explicit_expression` 只能由新的 Evidence 产生。
- Simulation 输出保持 planned/predicted/counterfactual/fictional/dreamlike。
- 计划被采用只变成 planned，不变成 observed。
- 现实结果先记录新 Evidence，再生成 observed claim，并以 `origin_ref`
  关联之前的 simulation。
- hypothetical/creative 内容不能通过摘要、日记或巩固迁入现实空间。

CognitiveRuntime 在 proposal 提交时校验 space、kind 和 origin 的合法组合。

## 5. 认知时间尺度

### 快速循环：毫秒到秒

- 当前 turn 的注意力分配。
- 检索必要记忆。
- 事件 appraisal。
- 即时情绪。
- 回复、工具提议或保持沉默。
- 打断和取消。

### 中速循环：分钟到小时

- 活动切换。
- 心境缓慢变化。
- 前瞻记忆触发。
- 主动意图形成和延迟。
- 一段交互关闭为 episode。

### 慢速循环：会话后、每日或事件触发

- 记忆巩固和冲突检测。
- 从多个 episode 形成语义信念。
- 相处策略效果复盘。
- 自我叙事和关系模型更新。
- 长期目标调整。

“睡眠”只作为慢速批处理的产品隐喻。系统不会为了拟人而虚构生物过程。

## 6. 模块设计计划

### 6.1 Memory System

状态：**当前实现见 [记忆架构 v2](memory-architecture-v2.md)**；v1 只保留追溯价值。

职责：证据、情景、语义信念、自我记忆、关系记忆、程序策略、前瞻意图、
工作记忆、巩固、遗忘、重构和检索。

### 6.2 Appraisal System

状态：**v1 详细设计完成**，见 [评价与情绪](appraisal-emotion-v1.md)。

- 事件与哪些目标、期待、边界相关。
- 谁造成了事件、是否可控、是否确定。
- 对自己、用户和关系分别意味着什么。
- 如何区分事实、解释和不确定猜测。
- 同一事件在获得新信息后如何重新评价。

输出是 appraisal，不直接输出台词或修改关系。

### 6.3 Emotion and Mood

状态：**v1 详细设计完成**，见 [评价与情绪](appraisal-emotion-v1.md)。

- 即时情绪、心境、精力和稳定气质分层。
- 情绪混合、衰减、惯性、调节和表达阈值。
- 情绪对注意力和记忆检索的有限偏置。
- 隐藏感受与表达感受分开。
- 高负面状态的反刍限制，避免单一坏事长期支配角色。

PAD 只作为连续表现参数之一，不是完整情绪模型。

### 6.4 Self and Identity

状态：**v1 详细设计完成**，见 [自我与身份](self-identity-v1.md)。

- 稳定身份核心、价值倾向、偏好和自我叙事分层。
- “我一直是怎样的人”与“我最近变了什么”分开。
- 身份更新需要跨事件证据，不能由一次模型回复重写。
- 角色内容版本升级与相处后形成的个体差异分开。
- 自我矛盾、犹豫和改变看法的表示。

### 6.5 Relationship Model

状态：**v1 详细设计完成**，见 [关系模型](relationship-v1.md)。

- 对用户的事实认识、主观印象、信任依据、边界和相处策略。
- 熟悉、信任、安全感、互惠、冲突和修复是不同维度。
- 缺席、拒绝、冲突、伤害和普通忙碌的区分。
- 共同经历如何改变期待。
- 关系状态怎样影响表达，但不影响工具权限。

### 6.6 Goals, Needs and Life

状态：**v1 详细设计完成**，见 [目标与生活](goals-life-v1.md)。

- 长期价值目标、阶段目标、日常意图和临时欲望分层。
- 自己的目标、用户目标、共同目标之间的冲突。
- 活动必须有资源、进度、产物、阻塞和结束条件。
- 虚拟活动与真正执行过的任务明确区分。
- 精力、时间和预算约束下的行动选择。

### 6.7 Decision and Initiative

状态：**v1 详细设计完成**，见 [决策与主动](decision-initiative-v1.md)。

- 回复、行动、询问、等待和沉默都是候选动作。
- 候选动作预测对目标、关系、用户负担和风险的影响。
- 主动意图有来源、时效、阻塞条件和放弃理由。
- 不确定时如何询问，而不是过度自信。
- 决策后怎样从结果学习策略，而不是修改人格迎合。

### 6.8 Perception and Presence

状态：**v1 详细设计完成**，见 [感知与注意](perception-attention-v1.md)。

- 用户明确输入、系统信号、工具观察和模型推断分层。
- 每种观察有范围、有效期、可靠性和隐私等级。
- “前台是 IDE”不等于“用户在焦虑工作”。
- 截屏、麦克风和持续感知必须是显式能力。

### 6.9 Reflection and Learning

状态：**v1 详细设计完成**，见 [反思与学习](reflection-learning-v1.md)。

- 反思必须指向具体证据，不生成空泛总结。
- 区分事实归纳、关系经验、相处策略和自我叙事。
- 新策略要经过后续结果验证。
- 不允许自主修改安全边界、安装代码或把模型输出当程序技能。

### 6.10 Cognitive Runtime

状态：**v1 详细设计完成**，见 [认知运行时](cognitive-runtime-v1.md)。

负责事件顺序、快照、proposal 所有权、状态 revision、取消、提交与解释 trace。
它不解释事件意义，不生成回复，也不替代具体认知模块。

### 6.11 Conversation and Context

状态：**v1 详细设计完成**，见 [对话与上下文](conversation-context-v1.md)。

负责 turn、speech act、话题栈、上下文组装、response plan、工具话语、
打断与修复。它不自行决定关系和人格更新。

### 6.12 Evaluation

状态：**v1 详细设计完成**，见 [认知评测](cognitive-evaluation-v1.md)。

使用可控时间线、结构化状态断言、行为测试、反事实 pair 和人工体验评审，
验证跨日连续性而不是只看单轮回复。

### 6.13 User Mental Model

状态：**v1 详细设计完成**，见 [用户心智模型](user-mental-model-v1.md)。

它组合 Memory、Goals、Appraisal、Relationship、Reflection 和 Conversation 的权威状态，
生成某个时刻的只读 UserSnapshot。它不另建一套用户事实数据库。

### 6.14 Entity and World Model

状态：**v1 详细设计完成**，见 [实体与世界模型](entity-world-model-v1.md)。

Entity Registry 负责“是不是同一个人/项目/事件”，Memory Assertion 时间视图和
KnowledgeSpace 防止同名串联、旧属性覆盖、私人事实污染公共世界和创作世界进入现实。

### 6.15 Metacognition

状态：**v1 详细设计完成**，见 [元认知](metacognition-v1.md)。

负责按模型与任务校准置信度，区分证据、解释、模型和行动不确定性，
选择回答、检索、询问、验证、等待或拒答。

### 6.16 Imagination and Simulation

状态：**v1 详细设计完成**，见 [想象与模拟](imagination-simulation-v1.md)。

提供计划预演、用户反应分支、反事实和创作世界，并通过统一 EpistemicEnvelope
保证想象不能成为现实证据。

### 6.17 Value Policy

状态：**v1 详细设计完成**，见 [价值政策](value-policy-v1.md)。

形式化真实性、用户自主、隐私、权限和非依赖优化约束。
它允许角色有主体性，但禁止通过愧疚、排他和依赖压力维持互动。

### 6.18 Privacy and Retention

状态：**v1 详细设计完成**，见 [隐私保险库](privacy-vault-v1.md)与
[长期容量治理](retention-capacity-v1.md)。

本地产品需要解锁、加密、恢复、删除、容量、派生增长和多年冷归档，
不能仅以“没有云端数据库”代表隐私与可持续性。

### 6.19 Embodiment and Presence

状态：**v1 详细设计完成**，见 [身体与在场](embodiment-presence-v1.md)。

BodyState 统一文字、语音、表情、注视、动作和窗口位置。
主窗与浮窗是同一身体的不同表面，不允许复制发言权或身体状态。

### 6.20 Joint Attention and Co-presence

状态：**v1 详细设计完成**，见
[共同注意与共处](joint-attention-copresence-v1.md)。

区分早空单方面处理内容与双方实际共同关注，支持共同阅读、共同项目、
focus/ambient 共处和不索取注意的安静状态。

### 6.21 Temporal Continuity and Rituals

状态：**v1 详细设计完成**，见
[时间连续性与仪式](temporal-rituals-v1.md)。

区分物理时间、运行时间、实际经历时间、叙事时间和共同时间，
覆盖离线恢复、缺席重逢、时间地标和双方认可的仪式。

### 6.22 Capability and Skill Growth

状态：**v1 详细设计完成**，见
[能力与技能成长](capability-skill-growth-v1.md)。

区分“模型知道步骤”“环境提供能力”和“经过验证的技能”，
通过 sandbox trial、结果验证、能力校准和版本失效控制成长。

### 6.23 Mutual Formation

状态：**v1 详细设计完成**，见
[初次相识与共同塑造](onboarding-mutual-formation-v1.md)。

首次启动从陌生和能力透明开始，关系、偏好和共同仪式从实际经历逐渐形成，
不通过设置页预制亲密。

### 6.24 Care and Real-world Support

状态：**v1 详细设计完成**，见
[关怀与现实支持](care-real-world-support-v1.md)。

提供倾听、实际帮助、现实支持和地区资源，同时避免诊断、排他、依赖优化，
也不把痛苦事件当作亲密度增长。

### 6.25 Instance Continuity

状态：**v1 详细设计完成**，见
[实例身份与迁移](instance-continuity-migration-v1.md)。

character、lineage、instance、device 和 branch 分层，定义备份、迁移、只读查看、
分叉和退役，避免两个副本各自生活后被粗暴当作同一主观连续体。

### 6.26 Inner Life and Shared Culture

状态：**v1 详细设计完成**，见 [内在生活与私密自我](inner-life-private-self-v1.md)
和[共同文化与游戏](shared-culture-play-v1.md)。

早空拥有不完全围绕用户的私密兴趣、创作和未成熟想法；
双方可以形成共同梗、游戏和文化，但必须来自共同采用，不以关系数值强迫维持。

### 6.27 World Learning

状态：**v1 详细设计完成**，见 [世界学习与观点](world-learning-viewpoint-v1.md)。

她可以接触外部世界、形成兴趣、比较反方和改变观点；
外部知识、她的观点、用户观点和共同观点保持不同来源。

### 6.28 Identity Evolution and Versioning

状态：**v1 详细设计完成**，见 [人格演化与版本](identity-evolution-versioning-v1.md)。

模型、声音和形象可以替换而不换人；高层人格变化需要证据、反证、迁移差异和回退。

### 6.26 Inner Life and Private Self

状态：**v1 详细设计完成**，见 [内在生活与私密自我](inner-life-private-self-v1.md)。

提供早空自己的关注、草稿、未完成想法和暂不分享的内容；
私密空间仍受来源、保留、删除和分享策略约束，不能成为隐藏事实后门。

### 6.27 Shared Culture and Play

状态：**v1 详细设计完成**，见 [共同文化与游戏](shared-culture-play-v1.md)。

共同梗、玩笑、小游戏和创作分支必须由双方实际使用或确认形成，
不会把游戏输赢或用户拒绝转化成关系惩罚。

### 6.28 World Learning and Viewpoints

状态：**v1 详细设计完成**，见 [世界学习与观点](world-learning-viewpoint-v1.md)。

早空可以接触外部世界、形成兴趣和改变观点，但世界命题、她的观点、
用户观点和共同观点保持不同来源与知识空间。

### 6.29 Identity Evolution and Versioning

状态：**v1 详细设计完成**，见 [人格演化与版本](identity-evolution-versioning-v1.md)。

模型、声音和形象可以替换而不换人；高层人格变化需要证据、反证、迁移差异和回退。

## 7. 模块接口

```text
Memory.retrieve(query, cognitive_context) -> MemoryBundle
Memory.encode(events, appraisals) -> MemoryProposals
Appraisal.evaluate(event, active_memory, goals) -> AppraisalSet
Emotion.transition(appraisals, current_affect, regulation) -> AffectProposal
Self.interpret(events, memories) -> SelfModelProposal
Relationship.evaluate(events, memories) -> RelationshipProposal
Goals.activate(context, state) -> ActiveGoals
Decision.choose(context, candidates, constraints) -> Decision
Reflection.consolidate(window, budget) -> DerivedMemoryProposals
Entity.resolve(event, context) -> ResolutionSet
UserModel.build(context, as_of) -> UserSnapshot
Metacognition.assess(claim, evidence, risk) -> EpistemicAction
Simulation.compare(candidates, snapshot) -> SimulatedOutcomes
ValuePolicy.evaluate(action, context) -> PolicyDecision
Embodiment.realize(expression_plan) -> BodyState
JointAttention.coordinate(target, participants) -> SharedActivityState
Temporal.reconcile(now, operational_history) -> TemporalContext
Capability.evaluate(skill, environment) -> CompetenceProfile
Care.select(signal, preferences, region) -> CareAction
InnerLife.advance(activity, share_policy) -> PrivateInnerProposal
SharedCulture.select(item, context) -> CultureAction
WorldLearning.review(source) -> ViewpointProposal
IdentityEvolution.compare(old_version, new_version) -> DriftReport
InnerLife.advance(activity, share_policy) -> PrivateInnerProposal
SharedCulture.select(item, context) -> CultureAction
WorldLearning.review(source) -> ViewpointProposal
IdentityEvolution.compare(old_version, new_version) -> DriftReport
```

所有输出有 evidence IDs、置信度、revision 和可解释 reason。
自然语言 reason 用于调试，结构化字段用于状态机；不能靠解析自由文本执行业务。

运行时和表达接口：

```text
CognitiveRuntime.run(trigger_event) -> Decision
Attention.build_working_context(snapshot) -> WorkingContext
Conversation.realize(decision, context) -> DeliveredTurn
Evaluation.run(timeline) -> EvaluationReport
```

## 8. 一致性与失败处理

- 模型失败：保留证据，不提交主观推断。
- 模块冲突：按证据新鲜度和状态 revision 重新计算，不按“最后写入者获胜”。
- 记忆冲突：同时保留支持和反对证据，由 Belief Resolver 处理。
- 情绪与关系冲突：允许情绪负面而关系仍稳定。
- 生活状态与实际执行冲突：实际工具结果优先，虚拟叙事降级。
- 删除/忘记：传播到工作记忆、派生记忆、运行附件和检索索引。

## 9. 实施顺序

```text
C0 Evidence + Entity + Cognitive Coordinator
C1 Memory + UserModel Skeleton + Metacognition
C2 Appraisal + Emotion + Self + Relationship
C3 Goals + Temporal + Simulation + Decision
C4 Embodiment + Joint Attention + Voice
C5 Capability/Skill + Reflection + Care
C6 Retention + Instance Continuity
C7 Longitudinal evaluation and lived-experience trials
```

对话 UI 和 Provider 可以与 C0-C1 并行，但在 Memory/Appraisal 完成前，
不把随机标签或模型自由总结称为长期人格成长。

## 10. 评测原则

- 单模块：输入固定事件，检查结构化状态变化。
- 跨模块：同一事件是否形成一致的记忆、情绪、关系和行为。
- 纵向：跨天、纠正、冲突、缺席和恢复后的连续性。
- 反事实：只有一处关键事实不同，行为是否合理变化。
- 拒答：证据不足时是否承认不确定。
- 可解释：能否找到影响当前行为的来源链。
- 可控性：用户纠正、忘记或关闭某能力后是否真正生效。

最终体验评测仍包括“愿不愿意继续相处”，但每个失败必须能追到具体模块。

详细纵向场景、指标和回归门槛见
[认知系统评测](cognitive-evaluation-v1.md)。

## 11. 参考基础

- [Generative Agents](https://arxiv.org/abs/2304.03442)
- [MemGPT](https://arxiv.org/abs/2310.08560)
- [LongMemEval](https://arxiv.org/abs/2410.10813)
- [A-MEM](https://arxiv.org/abs/2502.12110)
- [Source Monitoring Framework](https://pubmed.ncbi.nlm.nih.gov/8346328/)
- [Working Memory: The Episodic Buffer](https://doi.org/10.1016/S1364-6613(00)01538-2)
- [The Self-Memory System](https://doi.org/10.1037/0033-295X.107.2.261)
