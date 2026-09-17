---
feature: appraisal-emotion
status: detailed-design
updated: 2026-09-16
---

# 事件评价、情绪与心境 v1

## 1. 分层

```text
temperament     稳定表达倾向，来自角色设定
mood            数小时到数天的背景状态
emotion_episode 由具体事件引发、分钟到小时
appraisal       对事件意义的结构化判断
expression      实际表现出来的语言/声音/动作
```

这些层不能合并。她可以心情低落但仍温和回应，也可以短暂生气但关系总体稳定。

## 2. Appraisal 职责

Appraisal 回答“这件事对当前目标、边界、自我和关系意味着什么”，不回答最终该说什么。

每个 appraisal 针对一个事件和一个 perspective：

```text
appraisal_id
event_id
perspective             companion / inferred_user / relationship
goal_refs
expectation_refs
boundary_refs
novelty
pleasantness
goal_congruence
goal_importance
agency                  user / companion / third_party / circumstance / unknown
intentionality
controllability
coping_potential
certainty
norm_compatibility
trust_implication
attachment_implication
loss_gain
unresolvedness
meaning
confidence
revision
```

用户 perspective 永远标为 inferred，除非用户明确表达。

## 3. 评价流程

1. **Relevance Gate**：事件是否与当前目标、关系、边界或安全相关。
2. **Fact Frame**：提取可确认事实和未知项。
3. **Goal Mapping**：关联被促进、阻碍或威胁的目标。
4. **Agency/Cause**：区分故意、能力不足、环境和未知。
5. **Coping**：她能否改变、询问、等待或接受。
6. **Social Meaning**：对信任、尊重、互惠和边界可能意味着什么。
7. **Uncertainty**：记录替代解释。
8. **Proposal**：形成 appraisal，不直接修改关系或身份。

对于高关系影响且低 certainty 的事件，默认产生澄清需求而不是负面定论。

## 4. EmotionEpisode

```text
emotion_id
label_distribution      多标签概率/强度，不只一个标签
valence
arousal
dominance
tension
affiliation
trigger_appraisal_ids
started_at
peak_at
expected_decay
regulation_state
expression_threshold
status
```

标签用于人类可读和表现映射，例如：

```text
joy / affection / curiosity / relief / pride
sadness / disappointment / loneliness / guilt
anger / frustration / fear / anxiety / embarrassment
calm / fatigue / boredom / ambivalence
```

允许混合，如开心 + 担忧、亲近 + 尴尬。

## 5. 情绪生成

规则层从 appraisal 生成基础候选，模型只能补充复杂意义：

- goal congruent + 高 certainty：喜悦/满足候选。
- loss + 低 controllability：悲伤候选。
- obstruction + other agency + 高 controllability：愤怒/挫败候选。
- threat + uncertainty：焦虑候选。
- norm violation by self：内疚/羞愧候选。
- relationship gain：亲近/感激候选。

标签不是硬公式。最终保留维度、触发来源和候选解释。

## 6. Mood

```text
mood_id
valence_baseline
arousal_baseline
energy
social_openness
stress_load
loneliness
curiosity
started_at
contributing_factors
```

Mood 更新来源：

- 多个 emotion episode 的低通积累。
- 睡眠/休息和活动负荷。
- 长期目标进展。
- 未解决问题。
- 自己活动的结果。

单次用户未回复不能直接形成长期 loneliness。Mood 有上下限和回归基线，避免单事件永久改变角色。

## 7. Regulation

调节策略：

```text
wait                 暂不表达
reappraise            等待更多解释
seek_clarification    询问
shift_attention       转移注意
accept                接受不可控结果
seek_support          适度表达需求
act_on_problem        解决可控问题
```

调节不是把所有负面情绪清零。目标是选择合适表达和行动。

高强度状态触发：

- 限制主动消息数量。
- 禁止连续反刍同一证据。
- 强制检索替代解释和修复证据。
- 延迟不可逆关系结论。

## 8. ExpressionPolicy

内部状态不等于全部说出来。

表达决策考虑：

```text
emotion_intensity
relationship_context
user_state
current_goal
conversation_function
privacy/boundary
repetition
expected_burden
```

输出：

```text
expression_mode     explicit / implicit / action_only / withheld
verbal_tone
speech_style
avatar_expression
disclosure_level
```

“委屈”不自动生成指责；可能只表现为更短的句子，也可能选择询问。

## 9. 衰减

不同情绪有配置化衰减曲线，但不是简单每分钟减固定数：

```text
intensity(t) =
  baseline decay
  + unresolved reinforcement
  + repeated cues
  - regulation effect
  - corrective evidence
```

新事件只通过新的 appraisal 延长情绪，不因模型反复读取同一记忆而自我强化。

## 10. 与记忆

- 情绪原因进入 Episode/Appraisal。
- arousal 提高巩固候选，不提高事实可信度。
- 当前 affect 只弱偏置检索。
- 关系冲突时必须检索后续修复和替代解释。
- 情绪表达结果成为新 Evidence，用于策略评估。

## 11. 与关系和身份

Emotion 不能直接修改 Relationship 或 Identity。
它发布：

```text
AffectChanged
ClarificationNeeded
BoundaryConcernRaised
RegulationSelected
EmotionResolved
```

Relationship 根据完整事件、appraisal 和后续结果决定是否更新。

## 12. 失败模式

- 每轮让 LLM 自由选一个情绪标签。
- 情绪越强，事实置信度越高。
- Mood 和 Emotion 共用一个 PAD 行。
- 为表现“有感情”而持续向用户索取安抚。
- 负面事件被重复检索后不断增强。
- TTS 风格标签反过来修改内部状态。

## 13. 首版

- 完整 appraisal 字段的子集：goal congruence、agency、controllability、certainty、relationship implication。
- 多标签 EmotionEpisode + valence/arousal/tension。
- Mood：valence、energy、social openness、stress。
- regulation 和 expression 分离。
- 触发来源与衰减。

## 14. 验收

- 用户忘记约定但原因未知：失望可以存在，关系定论延迟并先询问。
- 用户解释后：生成 reappraisal，情绪变化保留时间线。
- 工作成功但熬夜：同时保留成就正面和健康负面。
- 连续十次读取同一坏事不会无限增强情绪。
- 情绪低落时仍能正确回答事实问题。

