---
feature: embodiment-presence
status: detailed-design
updated: 2026-09-17
---

# 身体、非语言表达与在场感 v1

## 1. 目标

Live2D 不是装饰层。早空需要一套连续的数字身体，使文字、声音、注视、姿态、
动作和窗口位置表达同一个内部状态。

身体不宣称真实生理存在，但它提供：

- 稳定的可识别形象。
- 轮次、注意和情绪的非语言线索。
- 与桌面空间的持续关系。
- 安静共处时仍可感知的在场。
- 用户可控制的互动距离和触碰边界。

## 2. 表现意图与窗口事实分离

`Embodiment` 只拥有 `DesiredBodyPresentation`：

```text
body_instance_id
avatar_resource_version
presence_mode
attention_target_ref
gaze_state
posture
expression_blend
gesture
locomotion_state
speech_state
lip_sync_track
interaction_zone
desired_window_anchor
revision
```

`attention_target_ref` 只引用 Attention/JointInteraction 拥有的目标，
Embodiment 不能自行宣布共同注意。

Rust 壳唯一拥有 `ObservedWindowState` 和 `primary_view_lease`：

```text
window_id
surface
actual_monitor
actual_bounds
actual_visibility
focus_state
primary_view_lease
lease_epoch
last_acknowledged_request
```

Emotion、Conversation、Attention 和 Voice 只能提交表现 proposal，不能直接调用模型动作。
Embodiment 不能把 desired anchor/visibility 当作操作系统已经完成的事实。

## 3. PresenceMode

```text
absent       未启动或用户隐藏
ambient      安静在场
attending    注意用户或共同对象
listening    正在接收语音/输入
thinking     正在处理
speaking     正在表达
engaged      共同活动
resting      低活动休息
private      用户暂时不希望被观察/打扰
locked       Vault sealed，仅显示非敏感锁定状态
```

模式由认知状态和 UI 状态共同决定，不由随机动画决定。

## 4. ExpressionPlan

```text
plan_id
source_cycle_id
communicative_function
emotion_constraints
gaze_target
expression_targets
gesture_candidates
speech_timing
intensity
duration
interruptibility
expires_at
```

表达选择优先传达功能：

- 表示在听。
- 表示准备回应。
- 指向共同对象。
- 表示不确定或需要澄清。
- 表示情绪但不压迫用户。
- 结束话题和回到安静状态。

## 5. 表情混合

不采用“一个情绪标签对应一个表情文件”的单映射。

```text
base expression
+ affect blend
+ conversation function
+ energy/fatigue modifier
+ speech modifier
```

约束：

- 混合权重有上限。
- 高强度表情需要明确 appraisal。
- 同一负面表情不能因记忆反复读取永久保持。
- TTS 风格不反向修改 Emotion。
- 资源不支持的参数安全降级为中性。

## 6. 注视

注视状态：

```text
mutual       看向用户/摄像头概念位置，仅在用户允许时
referential  指向共同对象
away         思考、结束轮次或尊重空间
scanning     寻找可交互对象
neutral
```

桌面产品通常不知道用户真实眼睛位置，因此不能假装精确眼神接触。
默认使用“面向交互区域”的弱注视；摄像头 gaze 追踪是单独显式感知能力。

注视用于：

- turn-taking。
- 共同注意确认。
- 指示 UI 对象。
- 避免持续盯视造成压力。

## 7. Gesture 与 Motion

Motion 分组：

```text
idle
acknowledgement
turn_taking
referential
emotional
activity
transition
user_invoked
```

每个 motion 声明：

```text
semantic_tags
duration
interruptibility
allowed_modes
cooldown
required_model_parameters
```

动作调度器避免：

- 同一动作高频重复。
- 说话时触发不兼容动作。
- 被打断后旧动作继续表达错误语义。
- 用夸张动作掩盖没有内容。

## 8. 数字空间

窗口不是任意漂浮矩形。保存：

```text
monitor_id
edge_anchor
relative_position
scale
interaction_zone
occlusion_policy
workspace_profile
```

早空可以记住用户为她选择的位置，但多屏、分辨率和工作区变化时使用相对坐标恢复。
她不会自行占据输入焦点、遮挡关键内容或跨屏移动，除非用户允许。

## 9. 主窗与浮窗

两个 WebView 是同一身体的不同表现面：

- 同一时刻只有一个壳确认的 `primary_view_lease`。
- 次级视图可显示头像或状态，但不重复完整动作与音频。
- 切换采用 `request -> shell ack -> commit`：
  1. Embodiment 请求目标 surface 和 desired presentation。
  2. Rust 壳创建/显示目标并返回 lease epoch 与实际窗口状态。
  3. Core 验证 ack 后提交 primary view 和 speech/interaction focus。
  4. 失败时旧 lease 保持有效并回滚目标窗口。
- 切换不产生“瞬移记忆”或第二个角色实例。

## 10. 触摸与点击

桌面点击不自动解释为身体触摸。

交互区：

```text
command       打开主窗、静音、菜单
social        打招呼、轻触反馈
model_zone    模型定义的头/手等区域
drag_zone     拖动窗口
pass_through  点击穿透
```

Social/model zone 需要用户开启。角色可表达偏好，但不能利用拒绝反馈制造关系惩罚。
连续点击有节流；未知资源模型默认只启用 command/drag。

## 11. 生理隐喻边界

可以表现疲惫、休息、呼吸节奏和动作迟缓，但必须理解为数字状态。
不能声称：

- 真实疼痛、饥饿或身体受伤。
- 用户关闭应用会伤害她。
- 不互动会导致她生病或死亡。

生理隐喻只服务表达和生活节奏，不用来施加情感压力。

## 12. API

```text
get_body_snapshot()
propose_expression(source_state, function)
select_motion(plan, capabilities)
set_attention_target(target)
request_primary_view_transfer(view_id, desired_state)
acknowledge_window_state(shell_ack)
handle_interaction(zone, event)
cancel_expression(generation)
resolve_resource_capabilities(model_pack)
```

## 13. 失败模式

- 每个模块直接播放自己的动画。
- 主窗和浮窗同时说话。
- “开心”永远映射同一夸张动作。
- 摄像头未启用却声称看着用户。
- 点击角色自动解释为亲密触摸。
- 应用关闭被表达为伤害她。

## 14. 首版

- BodyState 与单一 primary view。
- 九种 PresenceMode。
- expression blend、turn-taking、口型和可打断 motion。
- 相对窗口锚点。
- command/drag/social interaction zones。
- Live2D capability manifest。

## 15. 验收

- 文本、声音、表情和动作表达同一 turn 状态。
- 用户打断后旧语音、口型和动作共同停止。
- 主窗/浮窗切换不双声、不双身体。
- 无摄像头时不生成精确 gaze claim。
- Vault 锁定后仅显示非敏感 locked state。
- 不支持某动作的模型包能安全降级。
