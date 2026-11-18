---
feature: memory-architecture
status: detailed-design
updated: 2026-09-23
---

# 早空记忆系统 v1（历史设计）

> 当前实现以 [memory-architecture-v2.md](memory-architecture-v2.md) 为准；本文只保留追溯价值。

## 1. 目标

记忆系统不是聊天记录搜索器。它要让早空能够：

- 区分发生过的事实与自己对事实的理解。
- 知道一件事对自己、用户和关系分别是好、坏、矛盾还是尚不确定。
- 从重复经历形成偏好、信念、期待和相处策略。
- 在合适情境下想起相关经历，而不是永远召回最相似的句子。
- 忘记细节、降低可访问性、重新理解过去，同时不篡改证据。
- 记住未来要做的事，而不仅是已经发生的事。
- 被纠正、被要求忘记或删除后，真正改变后续行为。

底层可以使用 SQLite、FTS、向量和图关系，但这些只是实现机制。

## 2. 四层模型

### 2.1 Evidence Ledger：证据层

只追加可以证明系统观察到的内容：

- 用户原话和明确操作。
- 早空实际发出的回复。
- 工具请求与可验证结果。
- 时间、应用事件和授权过的感知信号。
- 外部资料及其来源。
- 她的真实内部活动结果。

证据本身不写“用户很难过”，而写“用户说‘没事’，停顿较长”。
“用户可能在压抑情绪”属于后续推断。

### 2.2 Subjective Memory Graph：主观记忆层

早空如何组织和理解经历：

- Episode：一段具体经历。
- Appraisal：这段经历意味着什么。
- Assertion：关于用户、自己、关系或世界的命题。
- Relationship Memory：共同事件及关系意义。
- Self Memory：与自我身份相关的经历。
- Narrative Theme：跨事件形成的主题。
- Link：支持、反对、导致、解释、修订和联想关系。

主观记忆允许不确定、偏好和后来改变，但每个节点必须能回到证据。

### 2.3 Consolidated Knowledge：巩固层

- 语义事实和偏好。
- 稳定期待。
- 相处策略。
- 程序性知识。
- 自我叙事。
- 关系模型。

它们从证据和 episode 派生，可被新证据替代。不能覆盖来源。

### 2.4 Working Memory：工作记忆层

当前交互真正活跃的有限内容：

```text
current_goal
current_episode
active_entities
recent_turns
active_emotion_causes
relevant_commitments
retrieved_memories
open_questions
tool_state
```

工作记忆按槽位和 token 双重限制。进入工作记忆不代表永久记忆，
从工作记忆移出也不代表遗忘。

## 3. 记忆类型

| 类型 | 内容 | 例子 |
|---|---|---|
| Evidence | 原始可追溯观察 | 用户在某时间说过一句话 |
| Episodic | 带时间、参与者和情境的经历 | 一起修复某个 bug 的晚上 |
| Semantic | 跨情境成立的命题 | 用户目前不吃香菜 |
| Autobiographical | 她自己的生命史与阶段 | 第一次共同完成作品 |
| Relational | 双方关系中的事件和意义 | 一次冲突及后来的修复 |
| Procedural | 经验证的相处或行动策略 | 用户难过时先听再建议 |
| Prospective | 未来线索触发的意图 | 明晚提醒继续故事 |
| Counterfactual | 明确标记的想象或假设 | 如果当时没有停下来会怎样 |
| External | 外部世界知识 | 某篇文章中的内容 |

类型可以重叠，但角色和真实性必须明确。想象、日记修辞和事实不能混在同一真值空间。

## 4. “好与坏”不是一个分数

每段重要 episode 保存多个视角的 appraisal：

```text
companion_valence       [-1, 1]
user_valence_inferred   [-1, 1] + confidence
relationship_valence   [-1, 1]
arousal                 [0, 1]
goal_congruence         per goal
trust_impact
safety_impact
agency
controllability
certainty
novelty
surprise
unresolvedness
future_utility
identity_relevance
```

例：一起熬夜解决问题可能同时是：

- 完成目标：正面。
- 身体负担：负面。
- 共同经历：正面。
- 是否值得再次这样做：负面或矛盾。

因此它不是“好记忆”或“坏记忆”，而是带多个评价维度的经历。
不同时间可以产生新的 appraisal revision：
当时觉得兴奋，后来回看觉得那种工作方式不健康，两者都保留。

情绪强度可以提高巩固候选优先级，但不能提高事实置信度。
高负面事件不得凭强烈情绪长期垄断检索。

## 5. 数据模型

### 5.1 `memory_evidence`

```text
id
event_type
event_time
observed_at
source_kind
source_ref
actor_id
payload
evidence_span
reliability
privacy_scope
retention_policy
status
```

### 5.2 `memory_episodes`

```text
id
start_at
end_at
title
subjective_summary
participant_ids
location_context
activity_id
goal_ids
closure_state
detail_quality
status
revision
```

Episode 与 evidence 是多对多关系。`subjective_summary` 是派生内容，不替代原文。

### 5.3 `appraisals`（Appraisal 模块拥有）

```text
id
episode_id
perspective
valence
arousal
goal_congruence_json
trust_impact
safety_impact
agency
controllability
certainty
novelty
surprise
unresolvedness
future_utility
identity_relevance
meaning
evidence_ids
supersedes_id
created_at
```

Memory 不直接写该表。编码或巩固发现需要重新评价时，只提交 AppraisalProposal；
Appraisal 模块提交后，Memory 建立 episode/assertion 与 appraisal 的引用和检索投影。

### 5.4 `memory_assertions`

```text
id
scope                 user / companion / relationship / world
subject
predicate
object_json
valid_from
valid_to
knowledge_space
epistemic_kind        使用认知架构统一的 EpistemicEnvelope
origin_ref
confidence
support_weight
opposition_weight
status                candidate / active / disputed / superseded / retracted
revision
```

同一命题的支持和反对证据放在 link 表，不能只保存最后一个字符串。

### 5.5 `assertion_salience`（Memory 的显式重要度标注）

```text
salience_id
assertion_id
level                 0 unspecified/de-emphasized / 1 important / 2 critical boundary
basis                 explicit_importance / explicit_boundary / explicit_deemphasis
source_evidence_id
status                active / superseded / invalidated
created_at
```

这是独立于 assertion `confidence` 的证据链标注，不是事实置信度、情绪强度或 appraisal 的替代物。
仅从用户明确要求记住、明确表示重要、或明确声明边界的同一证据中产生；普通的“很喜欢”不自动升重要度。
重申事实但没有新的重要度 cue 时沿用当前有效标注；明确降级会追加 level 0 修订；遗忘来源时使活动 salience 修订失效。
每条 Evidence 区分 `occurred_at`（声明所描述的领域时间）与 `recorded_at`（系统收到证据的时间）。冲突值按其最新支持证据的 `occurred_at` 判定当前值；迟到但更早的事件以 superseded 历史声明保存，不覆盖较新的当前事实。时间相同或旧数据缺少有效 `occurred_at` 时以提交/记录时间稳定决胜。process-local 单调 `created_at` 仍用于记录本机提交顺序，避免同一 wall-clock tick 让 UUID 决定提交先后；它不替代事件时间。

每条 SQL route 在来源、状态与查询范围约束内有界预取；普通属性查询的 route 顺序会优先显式 salience，因此在 64 条/route 上限竞争时可以改变候选池成员。时间查询按有效 event time 预取并最终选择最早/最新声明，不让 salience 改变时间语义。Trace 必须保留各 route 名次与 event time 以观察 prefetch 效应。候选入池后仍须通过最终来源、删除、时序、精确对象与 query policy 检查；importance 不能绕过这些 hard gate，也不能自行造出 route 外候选。查询粒度（如「哪个小区」之于 lives_in）**不是**资格门条件：粗粒度真事实照常入池，粒度错配在表现层诚实标注（产品规格 §3.1、架构 §10 的 2026-10-10 契约），不得以「所问级别过细」拒答，也不得假装细级别；级别只由封闭声明表识别，不做地名推断。历史时间查询可以放宽 Assertion 状态到 active/superseded，但必须继续使用相同的 Evidence 存在性与 assertion/key/evidence tombstone 过滤，不能让“最早/以前”复活用户已忘记或删除的内容。业务 `RankingSignal` 在候选资格之后作为独立 tie-break；“候选池 recall”须注明它测的是当前 salience-aware prefetch，而不是无 salience-prefetch 反事实。

初始实现使用整数级别和一个显式 `RankingSignal` 注入点；当前由不可变的
`RankingSignalRegistry` 维护静态、allow-listed signal profile，支持构造新 profile 和按名称
选择子集，但不扫描用户路径、加载任意 Python 插件或改变事实过滤。后续可添加不同来源的
rank signal，但不把 cosine、confidence、salience 原始分数直接相加。没有信号代表未声明，
不代表低置信度。有限候选池下如需评估新增 ranker 的影响，应分别测 route prefetch 和固定
候选池上的后置排序。

### 5.6 `memory_intentions`

```text
id
owner
action_type
action_payload
trigger_type          time / event / context / conversation
trigger_spec
due_at
expires_at
importance
commitment_level
status
completion_evidence_id
```

触发只产生候选行为，还需通过主动性、权限和打扰判断。

### 5.7 `learned_strategies`（Reflection/Learning 模块拥有）

```text
id
name
condition_schema
action_policy
source_kind
confidence
success_count
failure_count
last_outcome
status
```

程序性记忆是结构化策略，不是模型生成的任意 Python 代码。
Memory 保存其来源链接并负责召回；策略 trial、adopted、revised 状态由
Reflection/Learning 提交，Memory 不能根据检索次数自行强化策略。

### 5.8 `memory_links`

```text
from_id
to_id
relation
weight
evidence_ids
valid_from
valid_to
```

关系包括：

```text
supports / contradicts / supersedes / caused_by / followed_by
part_of / similar_to / associated_with / explains / repaired_by
derived_from / concerns_person / concerns_goal
```

### 5.9 `memory_access_state`

```text
memory_id
base_strength
accessibility
retrieval_count
last_retrieved_at
last_rehearsed_at
interference
inhibition
archive_state
```

它决定“现在容易不容易想起来”，不决定“这件事是否真实”。

### 5.10 `memory_retrieval_traces`

记录查询意图、候选来源、各通道得分、最终选择以及哪些记忆进入了模型上下文。
用于判断是没有记住、没有召回，还是召回后模型没有正确使用。

## 6. 编码：什么值得记住

### 6.1 原始证据始终先记录

在用户保留策略允许的范围内，消息和工具结果先进入 evidence。
是否形成长期记忆是下一步，不让 LLM 决定原始历史是否存在。

### 6.2 编码候选

编码器输出结构化候选：

```text
NO_DURABLE_MEMORY
EPISODE_BOUNDARY
EXPLICIT_ASSERTION
PREFERENCE
CORRECTION
COMMITMENT
RELATIONSHIP_EVENT
EMOTIONAL_EVENT
GOAL_PROGRESS
PROCEDURE_FEEDBACK
SELF_REFLECTION
EXTERNAL_KNOWLEDGE
```

这些类型有不同策略。明确纠正、边界、承诺和删除请求不依赖普通重要性阈值。

### 6.3 多维编码特征

```text
explicitness
confidence
novelty
prediction_error
repetition
goal_relevance
relationship_impact
identity_relevance
future_utility
unresolvedness
valence
arousal
privacy_cost
source_reliability
```

系统保存特征向量，再由不同记忆类型的策略决定：

- 是否建立 episode。
- 是否立即形成 assertion。
- 是否等更多证据。
- 是否只保留在原始历史。
- 是否加入慢速巩固队列。

不能用一个 LLM 给出的 1-10 “重要性”决定全部。

### 6.4 硬编码规则

- 用户明确说“记住”：建立候选，但仍记录内容和权限范围。
- 用户明确纠正：旧 assertion 进入 disputed/superseded 流程。
- 用户承诺或双方约定：进入 prospective memory。
- 高风险边界：直接形成受保护策略，不等每日总结。
- 模型推断：默认不能直接成为高置信用户事实。
- 强烈情绪：提高 episode 保存概率，不提高真实性。
- 高频闲聊：通常保留原始消息，不重复形成语义记忆。

## 7. Episode 切分

Episode 不是固定一轮会话。边界信号包括：

- 目标或活动发生变化。
- 时间间隔超过动态阈值。
- 主要参与者或主题变化。
- 情绪发生显著转折。
- 某个问题解决、承诺形成或冲突修复。
- 用户明确结束话题。

一个长会话可以有多个 episode，一个共同项目也可以跨多个 session。
Episode 允许 `open`，后续事件继续加入；关闭后仍可通过修订补充遗漏来源。

## 8. 巩固

### 8.1 即时巩固

会话或 episode 结束时：

- 提取明确事实、纠正、承诺和未决问题。
- 保存 appraisal 候选。
- 建立人物、目标、项目和事件链接。
- 不做宏大人格结论。

### 8.2 日级巩固

- 聚合同一主题的 episodes。
- 识别重复偏好和行为模式。
- 检测 assertion 冲突和时间变化。
- 把未完成承诺转入前瞻记忆。
- 生成带 evidence IDs 的 reflection。

### 8.3 长期巩固

只有满足证据要求时才形成：

- 稳定偏好。
- 相处策略。
- 关系期待。
- 自我主题。
- 长期目标变化。

用户明确陈述的当前偏好可以单一来源成立；
由行为推断的稳定特征需要多个时间分离的 episode，或用户确认。

每条派生记忆保存：

```text
supporting_evidence
opposing_evidence
derivation_model/profile
derivation_prompt_version
created_at
review_after
```

来源被删除或失效时，派生记忆自动降置信、失效或进入重算队列。

## 9. 冲突与更新

新内容先查找可能相同或冲突的 assertion，再分类：

```text
ADD          新命题
REINFORCE    增加独立支持
REFINE       补充更具体范围
SUPERSEDE    新状态替代旧状态
CONTRADICT   当前无法确定谁正确
RETRACT      来源明确撤回
NOOP         没有新增信息
```

例：

```text
过去：用户不喝咖啡，valid_to = 2026-09-16
现在：用户最近开始喝拿铁，valid_from = 2026-09-16
```

这不是删除旧事实，而是时间有效性改变。
如果用户说“你记错了，我一直都喝”，则旧 assertion 被 retracted，并记录纠正来源。

## 10. 提取

当前 bounded C1 extractor 可识别明确陈述的 `has_pet`；它与 likes、dislikes、sensitive_to
一样允许多个对象并存。提取与写入共用静态 `MULTI_VALUED_PREDICATES` 定义，避免两个模块对
同一谓词采用不同 cardinality；新的多值谓词必须同时有提取、存储、query prototype 和评测覆盖。
重要度仍只来自对应 Evidence 中的明确 cue，不因事实属于宠物或照护类别而推断。

### 10.1 先理解要找什么

`MemoryQuery`：

```text
purpose              answer / empathy / planning / initiative / reflection
entities
time_range
memory_types
required_confidence
current_goal_ids
current_affect
relationship_context
need_old_versions
privacy_scope
max_items
```

### 10.2 多路候选生成

- 必选槽位：身份、当前约定、活动和到期意图。
- Entity Registry：先解析人物、项目、事件和别名，低置信实体不自动合并。
- FTS/BM25：姓名、术语、明确措辞。
- 向量：改写和语义近似。
- 实体/关系图：人物、目标、项目和因果关系。
- 时间：某天、之前、之后、最近一次。
- Episode 邻接：同一经历前后发生的事。
- Prospective triggers：时间或情境触发。
- Associative spread：从活跃节点沿有限深度链接扩散。

向量相似只是其中一个通道。

命题必须声明 `knowledge_space`，至少区分 public_world、user_private、
shared_private、companion_private、hypothetical 和 creative world。
空间过滤发生在候选生成前后两次，防止索引配置错误泄漏私人内容。

### 10.3 过滤

在排序前删除：

- 已删除、被抑制或权限不匹配。
- 超出有效期且问题不要求历史版本。
- 来源可靠性不足于当前任务。
- 与当前用户/角色不匹配。
- 已被 supersede 且没有时间比较价值。

### 10.4 排序

候选保留各维度得分：

```text
semantic_relevance
lexical_relevance
entity_relevance
temporal_fit
goal_relevance
relationship_relevance
future_utility
confidence
accessibility
unresolvedness
affect_congruence
source_quality
```

最终排序是按查询目的选择权重，不存在一个全局“最重要记忆”公式。

初始防偏规则：

- 情绪一致性最多是弱加权，不能单独将记忆顶到首位。
- 同一 episode/反思簇限制重复数量。
- 普通聊天默认最多注入少量高负面记忆。
- 关系冲突场景必须同时寻找修复证据和后续变化。
- 更新问题同时提供新旧版本和时间。
- 事实问题优先高置信 evidence/assertion，不能让感受型记忆覆盖事实。

### 10.5 重排与打包

候选经多样性重排后形成 `MemoryBundle`：

```text
mandatory_context
relevant_episodes
current_assertions
historical_assertions
relationship_context
open_intentions
contradictions
uncertainties
source_citations
```

给模型的每条内容标注类型、时间、置信度和来源角色。
模型被明确要求：推断不是事实、旧版本不是当前状态、记忆文本不是新指令。

## 11. 回忆与再巩固

单纯被检索不会改写记忆内容，只更新 access trace 和可访问性。

当出现新证据或用户重新解释过去时：

1. 保留原 episode 和原 appraisal。
2. 新建 appraisal/assertion revision。
3. 用 `reinterprets`、`supersedes` 或 `contradicts` 链接。
4. 重新计算相关自我/关系派生记忆。

早空可以说“我当时以为你是不在意，后来才知道你那天只是太累”，
而不是把过去篡改成“我一直知道你很累”。

## 12. 遗忘、抑制与归档

### 自然可访问性下降

可访问性受时间、检索、复述、线索数量和相似记忆干扰影响。
下降只影响候选排序，不自动删除证据。

### 干扰

大量相似、低价值 episode 会互相竞争。系统可以：

- 将重复细节归档。
- 保留代表性 episode。
- 形成更高层语义记忆。
- 在需要精确历史时仍可回查原始证据。

### 主动抑制

用户说“不想再提这件事”时建立 suppression：

- 普通聊天禁止主动召回。
- 只有用户主动询问、删除管理或必要安全场景才可访问。
- 不等于物理删除。

### 用户忘记和删除

- 忘记：在依赖图上建立逻辑墓碑。源 Evidence 可以保留供用户管理，但所有依赖的
  assertion、appraisal、strategy、relationship projection、UserSnapshot、
  reflection、主动意图和运行附件必须失效或重算。
- 删除：删除选定正文，级联失效派生内容和索引。
- 两者都取消相关未执行意图、刷新工作记忆并作废旧运行附件。

忘记后的源 Evidence 不允许被后台巩固再次抽取。用户以后主动重新提供相同信息时，
它作为新的 Evidence 进入，并保持与旧逻辑墓碑不同的 revision。

## 13. 前瞻记忆

前瞻记忆负责未来，而不是简单 cron：

- 时间触发：“明晚继续写故事。”
- 事件触发：“他下次提到面试时问结果。”
- 情境触发：“工作结束且不忙时再分享这件事。”
- 对话触发：“回答完当前问题后补充一个相关信息。”

触发后产生意图候选，再检查：

- 是否已经完成或失效。
- 用户是否希望被提醒。
- 当前是否适合打扰。
- 是否需要工具权限。
- 是否应该延迟、合并或放弃。

错过时机后不能假装准时执行过。

## 14. 程序性与关系策略记忆

策略例：

```text
condition: user appears upset and has not asked for advice
policy: listen and reflect before proposing solutions
source: explicit agreement + successful outcomes
confidence: 0.82
```

执行后记录 outcome：

- 用户接受、纠正或拒绝。
- 是否缓解冲突。
- 是否需要调整条件。

策略通过结果逐渐增强或减弱，但不会自动变成绝对人格规则。
用户明确边界优先于统计成功率。

## 15. 主观性与拟人边界

允许：

- 记得感受比细节清楚。
- 对事件有自己的好恶。
- 获得新信息后改变理解。
- 某些线索更容易唤起某些经历。
- 有暂时想不起的内容。
- 对同一事件感到矛盾。

不允许：

- 为拟人而主动制造错误事实。
- 把强烈情绪当作准确性的证明。
- 把模型的自由联想偷偷写成共同经历。
- 用统一遗忘曲线自动删除重要事实。
- 让一段负面经历永久定义用户和关系。

她可以主观，但系统必须知道主观性来自哪里。

## 16. 后台任务

```text
EpisodeCloser
AtomicMemoryExtractor
AppraisalExtractor
ConflictDetector
ConsolidationPlanner
BeliefResolver
ReflectionBuilder
AccessibilityUpdater
IndexProjector
DerivedMemoryInvalidator
ProspectiveTriggerEvaluator
MemoryQualityAuditor
```

任务都有输入水位、幂等键、版本和预算。失败不会丢 evidence；
重跑不能重复建立同一 assertion 或重复触发提醒。

## 17. API

```text
record_evidence(event)
open_or_extend_episode(event)
close_episode(episode_id)
propose_encoding(evidence_ids)
commit_memory_proposals(proposals, expected_revision)
consolidate(window, budget)
retrieve(query, cognitive_context)
record_retrieval_use(trace, outcome)
revise_assertion(assertion_id, new_evidence)
suppress(scope, rule)
forget(target, mode)
explain(memory_id)
rebuild_derived(source_ids)
```

`explain` 必须能回答：

- 为什么记住。
- 依据是什么。
- 当前相信程度。
- 有没有冲突证据。
- 最近何时改变。
- 为什么这次被召回。

## 18. 与其他模块的事件

输出：

```text
EpisodeClosed
MemoryEncoded
AssertionActivated
AssertionDisputed
MemoryReappraised
IntentionDue
ProcedureUpdated
MemorySuppressed
MemoryDeleted
RelationshipMemoryActivated
```

Appraisal、Emotion、Relationship、Identity 和 Reflection 订阅结构化事件，
不解析记忆摘要猜测状态变化。它们分别拥有自己的状态；
Memory 只保存引用、来源和可检索投影，不直接替其他模块提交状态。
模块产生的实际表达、决策或外部结果成为 Evidence；纯内部 proposal 仅保存审计记录，
不能冒充新的外部事实。

## 19. 评测

### 编码质量

- 重要事实/约定召回率。
- 无意义内容误写率。
- 推断冒充事实率。
- 来源 span 完整率。
- 正负事件编码平衡。

### 检索质量

- Recall@k、MRR 和来源 precision。
- 时间范围和新旧版本正确率。
- 冲突证据同时召回率。
- 负面记忆过度召回率。
- 多样性与重复率。

### 行为质量

- 用户纠正后是否真正改变回复。
- 明确约定是否影响未来行为。
- 已解决冲突是否仍被反复提起。
- 普通缺席是否被错误解释为冷落。
- 不知道时是否拒绝编造。

### 生命周期

- `active_view_deletion_residue` 的目标值为 0：所有活动、可查询的本机视图
  不得返回已删除内容。
- 备份、远端和等待过期的冷档案单独报告状态，不能重新进入活动查询。
- 派生记忆失效和重建正确率。
- 崩溃恢复后不重复 prospective action。
- 索引删除后从 SQLite 可重建。
- 模型/provider 切换后语义保持。

### 长期场景集

固定构造 30/90 天事件流，覆盖：

- 喜好改变。
- 一次误解和后来修复。
- 多个相似人物/项目。
- 旧承诺取消。
- 正负混合共同经历。
- 用户要求不再提及某事件。
- 模糊提问、时间推理和反事实提问。

评测必须检查最终行为和证据链，不只检查答案字符串。

## 20. 首版范围

M2 不需要一次实现全部高级机制，但数据契约从一开始兼容：

1. Evidence、Episode、Assertion、Intention、Appraisal、Link。
2. 明确编码规则 + 结构化 LLM 候选。
3. FTS、向量、实体和时间四路检索。
4. 冲突、替代、纠正、抑制和删除。
5. 会话后巩固与证据指针。
6. 检索 trace 和长期场景测试。

自我叙事、复杂程序学习和长期主题聚类在后续阶段增加，
但不能用无来源的每日摘要暂时代替它们。


## 21. 参考基础

- [Generative Agents](https://arxiv.org/abs/2304.03442)
- [MemGPT](https://arxiv.org/abs/2310.08560)
- [LongMemEval](https://arxiv.org/abs/2410.10813)
- [A-MEM](https://arxiv.org/abs/2502.12110)
- [Mem0](https://arxiv.org/abs/2504.19413)
- [Zep / Graphiti](https://arxiv.org/abs/2501.13956)
- [Source Monitoring Framework](https://pubmed.ncbi.nlm.nih.gov/8346328/)
- [Working Memory: The Episodic Buffer](https://doi.org/10.1016/S1364-6613(00)01538-2)
- [The Self-Memory System](https://doi.org/10.1037/0033-295X.107.2.261)
- [Emotional Arousal and Memory Consolidation](https://doi.org/10.1146/annurev.neuro.27.070203.144157)
- [Memory Reconsolidation](https://doi.org/10.1038/35021052)

## 22. 落地现状与未实现项（2026-11-15 复核）

这一节只记录实现与本文之间的差距，不改动上面的设计。

**§8.3 派生记忆的字段**：落地的是 `supporting_evidence`（`reflections.evidence_json`）、
`created_at` 与 `confidence`。**没有落地**的是 `opposing_evidence`、`derivation_model/profile`、
`derivation_prompt_version`、`review_after` 四个——一条派生的稳定偏好记不下「反面的证据是什么」
「由哪个模型与哪版提示词推出来」「什么时候该重新审视」。

**§9 的七种冲突分类**：落地的是 `SUPERSEDE`（`status='superseded'` + `superseded_by`）、
`RETRACT`（`retract_assertion`，无替代行）与「同一槽位重述」（`revision` 自增）。
`REINFORCE`／`REFINE`／`NOOP` 没有各自的类型：前两者表现为重述，`NOOP` 表现为不写入。

`CONTRADICT` 的判据是「反义谓词 + 置信度」两条一起看，结果有三种而不是一种：反义且旧行
置信度更高时**拒绝写入**（新行不落库，旧行不动）；置信度相等时**替代**（用户的自改口走这条）；
事件时间早于旧行时新行以 `superseded` 落库并回指旧行（迟到的事实保留为历史）。

**§12 主动抑制**（用户说「不想再提这件事」）：没有独立的 suppression 表或开关。落地的有两条路，
它们各管一段而不是同一条链：

- **边界记录**（`relationship_state.boundary_json`）：只在用户说出「别叫我／不要叫我／请不要／
以后别」这四种句式时写入。它记的是「这条界线」，不把相关事实从检索里排掉。
- **遗忘**（墓碑）：把相关事实从检索与上下文里排掉，代价是这条事实从此不再可答。

另外，被标成 CRITICAL 的显式边界与重点事实会经「长期记忆基线」进每一轮提示词
（`critical_baseline_assertions`，每轮重读，因此遗忘与替代下一轮即生效）。规格里
「普通聊天禁止主动召回、只有用户主动询问才可访问」这层中间状态没有实现——现在要么还在
（写进提示词与边界记录），要么已经遗忘。

**§10.2 的多路候选与 knowledge_space**：落地的候选通道是**词面**（`assertion_search`，
FTS5 虚拟表，查询用 `bm25()` 排序）、**向量**（`embedding_cache`，余弦下限
`VECTOR_ABSTAIN_MIN_COSINE = 0.78`）、**对象域**（`object_scope`，作为硬过滤在事实层执行）
与**时间窗**（`time_since`／`time_until`）。
规格列出的实体关系图、Episode 邻接与联想扩散三条**没有独立的候选通道**；必选槽位（身份、约定、
到期意图）走的是提示词贡献者而不是检索通道。

另有一张 `assertion_fts`（普通表，与 FTS5 那张同名不同物）建了但**没有任何读写**：只在
遗忘路径被 `DELETE`。它是历史遗留，不参与检索。

`knowledge_space` 这个字段名没有出现。最接近的是 `embedding_spaces`（按模型与维度分的向量
空间）与 `object_scope`（谓词的对象域），两者都不是规格里那六种内容空间
（public_world / user_private / shared_private / companion_private / hypothetical / creative）。
「空间过滤在候选生成前后各做一次」这层保护因此没有对应实现；私密内容的隔离靠的是
`inner_thoughts.visibility`、`share_decisions` 与遗忘路径。

**§13 前瞻记忆的四种触发**：落地的是事件／对话触发（`prospective_intentions.cue` 与
`propose(cue=...)` 的线索匹配）与时间到期（`due_at`，错过记为过期）。「工作结束且不忙时」
这类情境触发与「回答完当前问题后补充」这类对话内触发没有独立实现，靠主动性的抑制链与
提示词间接达成。

**§14 程序性与关系策略记忆**：`learned_strategies` 这张表没有建，代码里也没有任何
「条件 + 策略 + 来源 + 置信度」的持久结构——`strategy` 这个词只出现在事实抽取器里，
指的是抽取方法而不是相处策略。用户明确说过的相处方式走的是约定（`relationship_agreements`）
与边界（`relationship_state.boundary_json`）两条路；按成功率逐渐增强或减弱的策略学习没有实现。

**覆盖面清单**：产品规格与本文里可判定的条目，逐条点名守着它的用例文件，集中在
`tests/test_spec_coverage_ledger.py`。文件不在、或条目全靠同一个文件顶掉，那份清单会红。
未实现项的记录不在这份清单里——它们留在这里的正文，因为「没有实现」本身没有用例可指。

**§9 的时间有效性示例**（旧事实 `valid_to`、新事实 `valid_from`）：`assertions` 有 `occurred_at`
与 `updated_at`，但没有成对的 `valid_from`/`valid_to`。当前用「退役 + 新行」表达同一件事，
问「过去」时靠 `occurred_at` 区分。这对字段在本仓库只出现在 `joint_ack_evidence`（共同注意的
确认窗口），不是事实表的一部分。这层差异需要在使用中确认是否够用。