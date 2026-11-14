---
feature: entity-world-model
status: detailed-design
updated: 2026-09-16
---

# 实体注册、时间世界模型与知识空间 v1

## 1. 职责

Entity Registry 只回答：

> 当前文本、事件和记忆里提到的东西，是否是同一个实体？

它拥有实体 ID、别名、合并、切分和提及解析。
它不拥有关于实体的事实；事实、信念和关系仍由 Memory 等模块拥有。

## 2. Entity

```text
entity_id
entity_type
canonical_label
lifecycle_status
created_from
merged_into?
created_at
revision
```

类型：

```text
person
organization
place
project
object
document
event
concept
creative_character
```

`creative_character` 与现实人物默认处于不同知识空间。

## 3. Alias

```text
alias_id
entity_id
text
normalized_text
language
alias_type
context_scope
valid_from
valid_to
evidence_ids
confidence
status
```

别名可以只在某个项目、群体或时间段有效。不能全局假设所有“小王”都是同一个人。

## 4. Mention

```text
mention_id
source_event_id
source_span
surface_text
candidate_ids
selected_id?
resolution_status
context_features
resolver_version
confidence
```

状态：

```text
unresolved
-> candidates
-> resolved
-> ambiguous
-> user_confirmed
```

低置信 mention 可以保持 unresolved。不能为了让图更整齐自动合并。

## 5. 消歧

候选评分使用：

- 实体类型。
- 当前话题和项目。
- 对话参与者。
- 时间有效性。
- 近期提及。
- 已有关系图。
- 语言和别名作用域。
- 用户明确说明。

自动 resolved 需要高门槛；影响私人记忆、关系或工具行动时要求用户确认。

## 6. Merge 与 Split

Merge：

```text
merge_operation_id
source_entity_ids
target_entity_id
reason
evidence_ids
reversible_until
```

合并不重写原始 evidence span，只更新解析映射。

Split 用于纠正错误合并：

```text
split_operation_id
original_entity_id
new_entity_ids
mention_reassignments
affected_claims
rebuild_jobs
```

Split 后 Memory、索引、UserSnapshot 和 Relationship projection 进入重建队列。

## 7. EventEntity

复杂经历可以建立稳定事件实体：

```text
event_entity_id
event_kind
participant_ids
time_interval
location_id?
evidence_event_ids
episode_id?
status
```

Evidence Store 仍拥有原子发生记录，Memory 拥有 Episode。
EventEntity 只提供稳定引用，不保存另一份自由文本“真相”。

## 8. Memory Assertion 的时间视图

Entity Registry 不创建或写入独立 Claim。下列结构是 Memory Assertion 的统一领域结构；
本模块只负责其中实体引用的解析、合并和切分，并生成只读 WorldView projection。

```text
claim_id
knowledge_space
epistemic_kind
origin_ref
subject_id
predicate
object_value_or_entity
valid_from
valid_to
observed_at
confidence
evidence_ids
opposing_ids
status
revision
```

时间轴区分：

- 事件何时成立。
- 系统何时知道。
- 当前是否仍有效。

## 9. KnowledgeSpace

使用认知架构统一的 `knowledge_space`，不在本模块维护第二套枚举：

```text
public_world
user_private
shared_private
companion_private
hypothetical
creative:<world_id>
```

查询必须明确允许的空间。规则：

- 用户私人经历不能证明公共世界事实。
- 外部网页不能覆盖用户对自己经历的明确陈述。
- hypothetical 不能进入 observed。
- creative world 的人物和事件不能与现实实体自动合并。
- companion_private 的日记内容不能默认暴露给外部工具。

## 10. 世界模型投影

World Model 是当前可用 claim 的时间切片视图：

```text
as_of
allowed_spaces
entities
active_claims
uncertain_claims
conflicts
causal_links
```

它不是永久保存的全局快照，也不是第二事实库，而是从 Memory Assertion 和
Entity Registry 按查询和时间生成。

## 11. 因果关系

只允许有限关系：

```text
caused_by
contributed_to
enabled
prevented
followed_by
correlated_with
```

`caused_by` 需要更高证据门槛。模型自由推断默认只能产生 `possible_cause` proposal。

## 12. 与 UserModel

UserModel 通过 `user_entity_id` 查询：

- 用户事实和信念。
- 用户目标。
- 与用户有关的事件。
- 别名和关系。

Entity Registry 不判断用户情绪、目标或关系。

## 13. API

```text
resolve_mentions(event, context)
confirm_resolution(mention_id, entity_id)
create_entity(type, evidence)
add_alias(entity_id, alias)
merge_entities(source_ids, target)
split_entity(entity_id, plan)
build_world_view(memory_assertions, query, as_of, spaces)
explain_entity(entity_id)
```

命题的增删改、冲突、时间版本和查询 API 始终由 Memory 提供。

## 14. 失败模式

- 同名人物经历串联。
- 错误合并后无法切分。
- 将私人信念当公共事实。
- 创作人物和现实人物共用 ID。
- 把事件摘要当第二份事实权威。
- 不保存 valid time，导致旧属性覆盖当前属性。

## 15. 首版

- person、project、event、document。
- 显式别名。
- 候选/ambiguous/人工确认。
- Merge/Split 可恢复操作。
- Memory Assertion 的实体/时间只读视图。
- 统一 EpistemicEnvelope 和 KnowledgeSpace。

不做开放世界百科知识图谱或复杂自动实体融合。

## 16. 验收

- 两个同名“小王”不会共享经历。
- 用户改名后旧别名仍能解析到同一实体。
- 过去与现在的属性按时间查询得到不同结果。
- 私人事实不会出现在 public_world 查询。
- 故事角色不会影响现实 RelationshipState。
- Split 后受影响的 claim 和索引全部重建。
