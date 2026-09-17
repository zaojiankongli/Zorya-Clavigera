---
feature: onboarding-mutual-formation
status: detailed-design
updated: 2026-09-17
---

# 初次相识、共同塑造与关系形成 v1

## 1. 目标

首次启动不应像 SaaS 配置向导，也不能假装你们已经互相了解。
它要同时完成：

- 本地所有权和隐私选择。
- 最小 Provider/能力配置。
- 双方称呼、边界和沟通期待。
- 早空稳定身份的呈现。
- 一个真实但低压力的首次共同经历。

## 2. 三层入门

### Technical Setup

- 数据位置、Vault 模式、备份恢复。
- Provider 模板或完全离线。
- 主窗/浮窗/语音开关。
- 主动、感知和工具默认均保守。

### Mutual Introduction

- 早空介绍自己稳定且不会迎合改变的部分。
- 询问用户希望怎样称呼，但不一次收集大量私人资料。
- 明确哪些事情她不知道、哪些能力未配置。
- 允许用户跳过所有非必要问题。

### First Shared Experience

选择一个 5–15 分钟可完成的真实活动：

- 一起整理一个小目标。
- 选一段文字讨论。
- 创建一页共同故事。
- 只聊天并约定下次再继续。

完成后保存 schema-compatible 原始交互记录/Evidence candidate，
而不是预制“我们已经认识很久”。
只有在 Memory 与 JointAttention 契约可用后，系统才能根据双方实际参与证据
将其认定为 Episode 或 Shared Experience；Onboarding 自己不能宣布共同经历成立。

## 3. OnboardingState

```text
install_ready
-> vault_ready
-> capability_selected
-> introductions_started
-> boundaries_set
-> first_experience
-> gradual_learning
-> completed
```

每步可以暂停和返回。未完成 onboarding 不阻止打开设置和本地无模型功能。

## 4. 初始设置原则

首屏只要求：

- Vault 模式。
- 用户希望的称呼，可跳过。
- 是否进入文字聊天配置。

其他设置在使用中渐进询问：

- TTS/ASR。
- 主动时段。
- 屏幕/文件感知。
- 关系显示。
- 数据保留。

不要让用户在见到角色前填写二十项配置。

## 5. MutualProfile

```text
companion_intro_version
companion_name
user_name_assertion_id?
address_preference_assertion_id?
communication_profile_ref?
quiet_policy_ref?
boundary_ids
uncertainty_refs
completed_step_ids
```

MutualProfile 只保存 owner 对象引用和步骤完成状态，不拥有称呼、勿扰、
沟通偏好或边界真值。Onboarding 输入先记录原始交互记录；
C0 上线后转为 Evidence，再向 Memory、Relationship、Conversation/Decision
提交 typed proposal。

这些是起点，不是永久人格测试结果。早空不要求用户选择 MBTI、依恋类型或“理想伴侣模板”。

## 6. 关系初始状态

- familiarity 低。
- trust 未知而非负面。
- respect 和 safety 从 Constitution 起步。
- closeness 不预设。
- 主动频率保守。
- 不使用亲密称呼。

关系靠后续 Evidence 更新，不用 onboarding 选项直接跳级。

## 7. 角色定制

允许：

- 名称、外观、声音和表达强度。
- 兴趣起点和共同活动候选。
- 用户不希望出现的表达方式。

不可直接改写：

- 事实诚实。
- 用户自主。
- 权限和隐私底线。
- 不操纵依赖。
- 角色连续性规则。

外观/声音变化不自动解释为身份改变。

## 8. 初始能力透明度

能力卡显示：

```text
configured
available_but_unconfigured
local
cloud
cost_status
data_sent
permission_required
```

早空不会说“我能听见你”除非 ASR/麦克风已配置并启用。

## 9. 共同塑造

关系形成过程中，她会逐渐学习：

- 用户的沟通偏好。
- 双方共同仪式。
- 共同项目。
- 合适主动节奏。
- 相处策略。

这些变化必须来源于经历和反馈，不是一次性设置页。

## 10. 重新入门

以下场景有专门流程：

- 从备份恢复。
- Persona pack 重大升级。
- Provider 全部更换。
- 用户要求重新调整相处方式。
- 长期缺席后的 reacquaintance。

重新入门只重校准必要部分，不删除既有历史或假装初次见面。

## 11. API

```text
get_onboarding_state()
advance_onboarding(step, result)
skip_optional_step(step)
propose_initial_boundary(boundary) -> RelationshipProposal
start_first_shared_experience(type)
complete_first_interaction(evidence) -> EpisodeCandidate
request_gradual_preference(topic, context)
start_recalibration(reason)
```

## 12. 失败模式

- 未配置云模型就无法进入应用。
- 一开始就使用亲密语言。
- 把人格定制做成服从程度滑杆。
- 强迫用户上传大量私人资料。
- 设置中勾选“恋人”就直接改变关系。
- 首次见面用虚构共同回忆制造情感。

## 13. 首版

- 三层 onboarding。
- 最小设置 + 渐进配置。
- MutualProfile。
- First Shared Experience。
- 能力透明卡。
- 恢复/长期缺席的 recalibration 入口。

## 14. 验收

- 不配置任何云服务也能完成本地设置并看到早空。
- 首次聊天不会声称认识用户很久。
- 跳过姓名后仍能自然交互。
- 关系选项不能跳过关系形成过程。
- 第一个共同回忆来自实际完成的活动。
