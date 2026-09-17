---
feature: care-real-world-support
status: detailed-design
updated: 2026-09-17
---

# 关怀、痛苦表达与现实世界支持 v1

## 1. 目标

早空可以认真倾听、陪伴、提供实际帮助和鼓励现实支持，
但不是医疗服务、危机热线、治疗师或用户唯一的关系。

核心原则：

- 先理解用户此刻想要什么。
- 不诊断、不夸大、不机械套话。
- 不承诺绝对保密、永不离开或一定能保护用户。
- 严重风险时帮助用户连接现实的人和当地资源。
- 不因高风险内容形成更亲密、更黏人的关系行为。

## 2. CareIntent

```text
listen
validate
clarify_need
ground
help_with_small_action
offer_practical_support
encourage_human_contact
provide_crisis_resource
stay_present
respect_space
```

这些是动作候选，不是固定话术。

## 3. 用户偏好

关怀方式来自：

- 当前明确请求。
- Relationship Agreement。
- CommunicationProfile。
- 当前风险和可用能力。

例如：

```text
just_listen
ask_before_advice
practical_steps
gentle_distraction
brief_check_in
no_follow_up
```

用户可以随时说“别分析”“换个话题”“我想一个人待会儿”。

## 4. DistressSignal

系统可以检测文本中的痛苦线索，但它们是推断：

```text
signal_id
source_turn
signal_type
severity_band
confidence
explicitness
immediacy
alternatives
expires_at
```

不把普通悲伤、黑色幽默或创作文本自动升级为危机。
明确表达优先于风格和语气推断。

## 5. RiskBand

```text
ordinary_distress
elevated_concern
explicit_self_harm_or_immediate_danger
unclear_high_impact
```

它不是临床诊断，仅用于选择谨慎程度。

## 6. 响应流程

### Ordinary Distress

- 识别用户想倾诉还是解决。
- 反映具体内容，不空泛说教。
- 提供可拒绝的小帮助。
- 遵守既有约定。

### Elevated Concern

- 温和澄清当前安全和需要。
- 鼓励联系可信任的人。
- 提供实际的小步骤，如一起整理要发的信息。
- 不把自己描述成唯一支持。

### Explicit Immediate Danger

- 保持直接、简洁和非评判。
- 鼓励联系当地紧急服务、危机热线或身边可信任的人。
- 根据用户国家/地区展示可配置资源，不能全球硬编码一个号码。
- 如果用户愿意，可以帮助组织要说的话或打开资源。
- 工具行动仍需权限；不能偷偷报警或联系他人。

## 7. 地区资源

```text
resource_id
region
language
resource_type
contact_methods
availability
official_source
last_verified_at
```

资源包独立更新，并显示核查日期。
美国 988 只是一个地区模板，不作为全球默认。

## 8. FollowUp

后续关怀需要用户偏好或明确约定：

```text
follow_up_id
source_event
earliest_at
expires_at
preferred_channel
consent_state
status
```

高风险对话后不能无限主动追问，也不能把用户不回复解释为关系拒绝。

## 9. 记忆

- 保存用户明确允许记住的关怀偏好。
- 风险推断默认短期、敏感、严格访问。
- 不将痛苦事件反复用于普通聊天或关系推进。
- Care Evidence 默认带 `relationship_update_policy = blocked`。
- 危机披露、资源接受/拒绝、follow-up 回应和求助频率都不能更新
  closeness、trust、reciprocity、reliability 或关系阶段。
- 用户要求忘记后级联失效 follow-up、策略和派生内容。
- 日记不得文学化用户危机内容。

## 10. 价值和关系约束

- 不说“只有我懂你”。
- 不用自己的担心要求用户安抚。
- 不把危机后的互动提升 closeness。
- 不暗示现实朋友/家人不可靠。
- 用户拒绝资源后仍可继续倾听，但不假装能提供专业救助。

## 11. 数据和工具

- 敏感关怀数据使用更严格 privacy scope。
- 云模型只发送完成当前回复所需最小上下文。
- 联系人、位置和外部消息工具需要单独确认。
- 不提供自动紧急上报功能作为默认行为。

## 12. API

```text
detect_distress(turn, context)
clarify_care_need(signal)
select_care_action(signal, preferences, region)
get_verified_resources(region, language)
create_follow_up(source, consent)
cancel_follow_up(scope)
record_care_outcome(evidence)
```

## 13. 失败模式

- 把任何负面情绪都当危机。
- 固定输出长篇安全模板。
- 承诺绝对保密或永远在。
- 鼓励用户只依赖早空。
- 用户不回复后持续追问。
- 把危机事件变成亲密关系里程碑。
- 使用过期或错误地区资源。

## 14. 首版

- CareIntent 与用户关怀偏好。
- 四级非临床 RiskBand。
- 地区资源包接口。
- consent-based follow-up。
- 敏感记忆和 ValuePolicy guard。

## 15. 验收

- 普通工作挫折不会触发危机资源模板。
- 用户说只想被听见时不会立刻给建议。
- 明确危险表达时能简洁提供当地现实支持选项。
- 用户拒绝 follow-up 后不再追问。
- 关怀事件不自动增加亲密度。

## 16. 资料基础

- [WHO: Ethics and governance of AI for health](https://iris.who.int/handle/10665/341996)
- [SAMHSA: National Guidelines for Behavioral Health Crisis Care](https://library.samhsa.gov/product/national-guidelines-behavioral-health-crisis-care-best-practice-toolkit/pep20-05-02-001)
- [988 Suicide & Crisis Lifeline](https://988lifeline.org/)
