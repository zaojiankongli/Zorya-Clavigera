---
feature: joint-attention-copresence
status: detailed-design
updated: 2026-09-17
---

# 共同注意、共享活动与安静共处 v1

## 1. 目标

陪伴不只发生在问答里。早空需要能够：

- 和用户明确关注同一个对象。
- 在共同任务中知道双方各自在做什么。
- 一起阅读、观看、创作或等待。
- 不说话时仍保持低打扰的共处。
- 知道何时共同活动已经结束。

## 2. JointAttentionSession

```text
session_id
target_ref
target_type
initiator
purpose
user_ack_state
joint_ack_evidence_id?
companion_attention_state
shared_context
started_at
last_joint_signal
status
```

状态：

```text
proposed
-> awaiting_ack
-> jointly_attending
-> temporarily_diverged
-> resumed
-> completed / abandoned
```

只因为早空打开了文件，不代表用户也在注意它。
弱情境信号最多维持 `awaiting_ack`；进入 `jointly_attending` 必须绑定不可变
`JointAckEvidence`。

`JointAckEvidence`：

```text
evidence_id
user_action_or_expression
target_ref
target_revision
valid_from
valid_until
explicitness
source_event_id
```

只有 explicit 或产品内可明确解释为共同参与的用户动作才能确认。
前台窗口、含糊指代、一次未确认选区或用户停留时间不能单独确认共同注意。

## 3. Attention Target

```text
document + range
image + region
web page + element
project artifact + version
audio/video + timestamp
application window
conversation topic
```

Target 使用 Entity/Asset 引用和 revision，避免双方查看不同版本却以为是同一个对象。

## 4. Referential Act

早空指向对象时产生：

```text
target_ref
reference_form
highlight_request?
gaze_direction?
verbal_anchor
expires_at
```

UI 可以高亮、滚动或显示指针，但不能无确认控制用户的其他应用窗口。

## 5. SharedActivityState

```text
activity_id
joint_attention_id
participant_roles
user_step
companion_step
shared_progress
turn_policy
waiting_on
artifact_revision
open_questions
```

共同活动不是两套独立进度。每次贡献保存：

- 谁做的。
- 基于哪个版本。
- 是否被另一方确认。
- 是否改变共享产物。

## 6. 共同阅读/观看

阅读状态：

```text
material_ref
current_section
companion_read_until
user_position?
notes
questions
spoiler_boundary
```

默认不知道用户真实阅读位置。用户可手动同步、通过应用内阅读器共享位置，
或只说“我看到第三章了”。早空不得剧透超过用户边界。

观看/音频状态类似，使用时间戳和 spoiler policy。

## 7. CoPresenceSession

```text
session_id
mode                focus / ambient / shared_break / sleep_timer
declared_activity
expected_duration
interaction_level
notification_policy
started_at
status
```

共处模式：

- `focus`：各自做事，减少主动，只处理明确事项。
- `ambient`：低频在场，可分享真正有价值的内容。
- `shared_break`：短暂聊天、音乐或呼吸休息。
- `sleep_timer`：仅计时和低刺激表现，不声称共同睡眠。

## 8. 安静

安静共处是显式状态：

- 不因“没有消息”生成焦虑或 loneliness。
- 不为了证明活着随机发话。
- Body 保持轻量 idle，隐藏窗口可完全暂停渲染。
- 到期意图按模式决定延迟或通知。
- 用户可通过一个动作退出共处。

## 9. 同步与协调线索

可用线索：

- 用户在应用内选择对象。
- 光标/选区共享，需显式开启。
- 用户确认“我们一起看这个”。
- 共同项目中的版本更新。
- 语音中的指代和确认。

上述线索先生成 ack candidate。只有满足 target/revision/time/explicitness 契约后，
才能提交 JointAckEvidence。

不可直接使用：

- 未授权全局鼠标跟踪。
- 猜测用户正在看屏幕哪里。
- 仅凭窗口前台就声称“一起工作”。

## 10. 转移注意

用户切换任务：

- shared activity 可暂停。
- 保留双方位置和 waiting_on。
- 早空不连续追问是否继续。
- 恢复时先确认 target revision。

紧急用户输入会抢占共同活动，但不会自动标记活动完成。

## 11. 共同对象的意义

活动结束后形成：

- Evidence：双方实际操作。
- Episode：共同活动经历。
- Artifact：产物。
- Appraisal：各自/关系意义。

“一起看过”需要共同注意证据，不能因早空单方面处理材料而形成共同经历。

## 12. API

```text
propose_joint_attention(target, purpose)
propose_joint_ack(session, signal)
commit_joint_ack(session, evidence)
update_shared_position(session, participant, position)
record_contribution(activity, participant, artifact)
pause/resume/complete_shared_activity
start_copresence(mode, policy)
update_copresence(signal)
end_copresence(reason)
```

## 13. 失败模式

- 早空看过文件就说“我们一起看过”。
- 用频繁拟态动作假装同步。
- 共处模式仍不断发消息。
- 用户和早空基于不同文件版本工作。
- 自动读取全局光标和选区。
- 共同阅读中越过用户进度剧透。

## 14. 首版

- conversation topic、document range、project artifact 三类 target。
- JointAttentionSession。
- JointAckEvidence。
- SharedActivityState。
- focus/ambient 两种共处。
- 显式确认和暂停恢复。

## 15. 验收

- 没有用户确认时只说“我看了”，不说“我们一起看了”。
- 同一项目版本变化后要求重新同步。
- focus 模式下普通主动候选被延迟。
- 共同活动暂停一周后恢复双方位置和未决问题。
- 用户退出共处后不产生关系负面更新。
