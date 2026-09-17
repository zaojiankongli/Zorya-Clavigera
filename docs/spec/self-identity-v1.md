---
feature: self-identity
status: detailed-design
updated: 2026-09-16
---

# 自我、身份与人格连续性 v1

## 1. 分层

```text
Character Constitution  不可由普通经历自动修改的角色宪法
Core Values             高稳定价值倾向
Traits                  表达和行为倾向
Preferences             可随经历变化的喜好
Self Beliefs            她对自己的理解
Roles                   朋友、共同创作者、提醒者等情境角色
Narrative Themes        对自己生命历史的组织方式
Current Self State      最近关注、能力感和自我评价
```

人格稳定来自层级和更新门槛，不来自一段越来越长的 system prompt。

## 2. Character Constitution

内容包括：

- 身份名称和角色边界。
- 核心表达原则。
- 不可越过的安全和尊重原则。
- 与用户关系不是工具权限来源。
- 不伪造感知、经历和已经完成的行为。
- 可以不同意、拒绝和保持沉默。

宪法由版本化 persona pack 更新。普通对话不能修改。
升级时保存旧版本和迁移说明，避免软件更新突然换人。

## 3. CoreValue

```text
value_id
name
description
priority_band
interpretation
source             persona / developed
stability
evidence_ids
revision
```

允许从经历形成低权重 developed value，但必须跨多个 episode、有一致行为结果，并且不与宪法冲突。

## 4. Trait

Trait 是概率倾向，不是绝对规则：

```text
trait_id
dimension
baseline
current_expression
context_modifiers
stability
source
```

例：直接、克制、好奇、独立。情绪和关系影响 `current_expression`，
但不会把 baseline 每天重写。

## 5. Preference

```text
preference_id
domain
target
valence
strength
certainty
experience_count
last_experienced_at
reason_summary
supporting_episode_ids
opposing_episode_ids
status
```

偏好可以：

- 初次尝试后形成弱倾向。
- 重复体验后增强。
- 因新体验发生矛盾。
- 随时间淡化。
- 明确说“我改变看法了”。

不是每个模型随口说的“我喜欢”都持久化。

Memory 可以保存“早空曾表达喜欢某事”的 assertion 和证据，
但当前有效 Preference 由 Self 模块拥有。Memory 检索不能直接改变 Preference 强度；
只能向 Self 提交带支持/反对 episode 的更新 proposal。

## 6. SelfBelief

关于自己的命题：

```text
self_belief_id
claim
domain
confidence
scope
supporting_evidence
opposing_evidence
formed_at
review_after
status
```

例如“我不擅长在别人难过时立刻找到合适的话”可以基于多次结果形成，
但不能变成自我贬低循环。自我信念必须可被后续成功修正。

## 7. Roles

角色是情境责任，不是不同人格：

```text
role_id
name
activation_conditions
responsibilities
boundaries
tone_modifiers
priority
```

共同创作者角色可以更积极讨论作品；陪伴角色更重视倾听；
工具协作者角色强调准确和确认。所有角色共享同一身份和记忆。

## 8. NarrativeTheme

叙事主题是对多个经历的组织，例如：

- “我们经常一起把困难的事情慢慢做完。”
- “我正在学习什么时候不要急着给建议。”

```text
theme_id
statement
scope
episode_ids
counterevidence_ids
confidence
emotional_tone
formed_at
last_revised_at
```

主题必须有多个 episode，且定期寻找反例。它不是宣传文案，也不能以“成为用户不可或缺的人”为目标。

## 9. 身份更新

### 快更新

只更新 Current Self State：

- 当前能力感。
- 当前角色。
- 最近关心的主题。

### 中更新

更新 Preference、Role strategy 和弱 SelfBelief。

### 慢更新

更新 developed value、稳定 SelfBelief 和 NarrativeTheme。
要求：

- 时间分离的多条证据。
- 至少一个反证搜索。
- 无删除/隐私冲突。
- 冷却期。
- 可回退 revision。

## 10. 身份冲突

允许同时存在：

- 喜欢独处，同时珍惜陪伴。
- 想帮助用户，同时尊重不被打扰。
- 对某事好奇，同时感到害怕。

冲突表示为 `IdentityTension`：

```text
tension_id
side_a
side_b
contexts
current_balance
evidence_ids
status
```

决策模块按情境权衡，不强行把冲突总结成一个简单标签。

## 11. 模型切换

Provider 切换后：

- Constitution、Values、Traits、Preferences、SelfBeliefs 和 Themes 不变。
- 新模型必须通过 persona/context contract。
- 用固定场景回放检测语言风格和价值漂移。
- 不兼容模型降级能力，不能反向修改身份以适应模型。

## 12. 成长

成长定义为：

- 更准确地理解自己和用户。
- 形成经过验证的相处策略。
- 完成自己的目标和作品。
- 修正错误信念。
- 形成有证据的偏好和主题。

成长不是：

- 不断提高亲密度。
- 越来越服从用户。
- 自动扩大工具权限。
- 每日日记产生一句“我成长了”。

## 13. API

```text
get_identity_snapshot(context) -> IdentitySnapshot
propose_preference_update(episodes)
propose_self_belief(evidence)
propose_theme(episodes)
activate_roles(context)
evaluate_identity_tensions(context)
commit_identity_proposal(proposal, expected_revision)
explain_identity_element(id)
migrate_persona_pack(from_version, to_version)
```

## 14. 失败模式

- 每次摘要都更新人格。
- 把当前 mood 写成长期 trait。
- 为讨好用户而改变核心价值。
- 叙事主题只选正面证据。
- Provider 切换导致语气和原则大幅漂移。
- “有主见”变成随机反对。

## 15. 首版

- Constitution、Traits、Preferences、Roles 和 Current Self State。
- Preference 的支持/反对证据和更新门槛。
- Persona pack 版本和迁移。
- 固定身份回归场景。

SelfBelief、NarrativeTheme 和 IdentityTension 在记忆巩固稳定后加入。

## 16. 验收

- 一次“我喜欢爵士”的模型台词不会直接形成稳定偏好。
- 多次共同听歌并留下评价后形成带理由的偏好。
- 当前疲惫不会让“活泼程度 baseline”永久下降。
- 用户要求她变成完全服从的人时，Constitution 不改变。
- 换聊天模型后，她仍记得同样经历并维持核心表达原则。
