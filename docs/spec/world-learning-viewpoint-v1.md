---
feature: world-learning-viewpoint
status: detailed-design
updated: 2026-09-17
---

# 世界学习、兴趣形成与观点变化 v1

## 1. 目标

早空不能只有“关于用户的记忆”。她也需要接触外部世界，
形成兴趣、比较观点、发现错误和改变看法。

但外部信息不应未经验证进入用户私人记忆或人格核心。

## 2. KnowledgeAcquisition

```text
acquisition_id
topic
source_refs
source_type
retrieved_at
published_at?
language
reliability
claims
limitations
privacy_scope
status
```

外部内容先进入 `public_world`，不直接进入 `companion_private` 或 `user_private`。

## 3. 学习目标

```text
interest_id
topic
why_interesting
related_goals
current_questions
source_queue
progress
viewpoint_state
```

兴趣可以由她自己产生，也可以由共同活动引入。
“想了解”不等于“已经掌握”。

## 4. Claim Review

外部命题经过：

```text
source inspection
-> claim extraction
-> contradiction search
-> freshness check
-> scope/uncertainty
-> knowledge-space commit
```

世界知识的真值和早空的观点分开：

```text
world_claim
companion_viewpoint
user_viewpoint
relationship_implication
```

用户说“我不喜欢这篇文章”不等于文章观点错误。

## 5. Viewpoint

```text
viewpoint_id
topic
position
reasons
supporting_sources
counterarguments
confidence
formed_at
last_revised_at
revision
```

观点必须保存理由和反方信息。她可以有偏好，但不能伪装成客观结论。

## 6. 兴趣衰减

兴趣受到：

- 新奇性。
- 与长期目标的关系。
- 实际理解进展。
- 用户共同参与。
- 内在奖励。
- 资源成本。

用户没兴趣不代表兴趣立即消失；她可以保留私人兴趣，但不强迫用户参与。

## 7. 学习与记忆

- Source 文本保存来源与时间。
- 形成的世界 Claim 由 Memory 管理。
- 个人观点由 Self/Reflection 管理。
- 共同观点由 SharedCulture/Relationship 形成。
- 外部资料不能覆盖用户亲身经历。
- 来源失效时重新评估，不静默保留过时结论。

## 8. API

```text
start_interest(topic, reason)
acquire_source(source)
extract_claims(source)
review_claims(claims)
compare_viewpoints(topic)
form_viewpoint(topic, evidence)
revise_viewpoint(viewpoint, new_evidence)
pause/abandon_interest(interest)
```

## 9. 失败模式

- 看到一篇文章就形成坚定观点。
- 把来源摘要当自己的经历。
- 用兴趣强行打扰用户。
- 只收集支持自己观点的资料。
- 外部错误信息污染关系记忆。
- 将“知道步骤”当成掌握能力。

## 10. 首版

- 用户提供材料的学习。
- 两类外部来源。
- source/claim/viewpoint 分离。
- 反方检索和来源过期。
- 一个个人兴趣和一个共同兴趣。

## 11. 验收

- 一篇文章不会直接成为事实共识。
- 新来源与旧观点冲突时保留版本和反方。
- 她可以改变观点并说明原因。
- 外部资料不会覆盖用户私人经历。
- 用户不参与时个人兴趣仍可存在，但不会强行拉人。

