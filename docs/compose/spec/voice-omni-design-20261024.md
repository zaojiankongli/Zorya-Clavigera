---
feature: voice-omni-design
status: 设计切片（P-159；**不是**验收通过）
updated: 2026-10-24
---

# P-159：实时语音会话（voice.omni.*）的设计契约

> 这一片**只写设计，不写功能代码**。它是 P-155 账本里最后一块没有入口的能力（4 条命令），
> 也是唯一一块**必须先定契约**的：会话是有状态的、要麦克风、要打断、要断线降级。
> 按仓库纪律，**设计完成不等于应用验收通过**——这里没有一行界面，也没有一条 e2e。

## 1. 现状（读代码得到的事实）

- 四条命令都在 `core/src/sora/ipc/handlers/voice.py`：
  - `voice.omni.start` → 建会话（`ctx._realtime_factory`）；**未配置时**回 `unavailable: omni realtime not configured`；
  - `voice.omni.send_audio {audio_base64}` → 上行一帧；**没有活动会话**时回 `unavailable: omni realtime session not active`；
  - `voice.omni.interrupt` → 让会话停下来（打断她说话）；没有会话也返回 ok（`interrupted: true`）；
  - `voice.omni.close` → 关会话并取消 pump；幂等。
- `start` 已经带**发言权互斥**：有回合在跑时拒绝，并指向 `conversation.cancel`（model-face-routing §4.4）。
- **零 Provider 下 `/voice.omni.start` 一定失败**（`omni_settings_from_env()` 为 None）。这是本仓的基线状态，
  否缺陷。
- 壳**已经有麦克风采集**（`useCompanion` 的 `MediaRecorder` → `voice.transcribe`，ASR 路径）与**回放**
  （`audio/speak.ts`，AudioContext + 口型包络）。omni 需要的是**PCM 分片**，不是 webm 分片。

## 2. 契约（要钉死的东西）

### 2.1 状态机

```
idle --start--> starting --ok--> active --interrupt--> active
                                  |  \--close--> closing --> idle
                                  \--error--> idle（带最后一条错误）
```

- **只有一个会话**：`start` 在 active/starting 时拒绝（`voice_error: already active`）。
- `close` 幂等（重复 close 不报错）。
- `interrupt` 只对 active 有意义；对 idle 调用是**无害的 no-op**（现状就是如此）。

### 2.2 事件

- 会话越过每个状态都发 `voice.state`（现状：`{omni: true, ...}`）。**设计上要求**这些字段可判别：
  `{omni: true, state: "starting"|"active"|"closed"|"error", error?: string}` —— 壳只读 `state`，不猜顺序。
- 会话下来的音频（她说话）**必须**走一个壳能识别的字段（现状 `audio_base64` 由 pump 广播；设计上要确认
  是 `voice.state.audio_base64` 还是独立事件）——**这一条是当前代码与设计之间唯一的未定项**，
  实现前必须先读 `sora/ports/omni*` 的 pump 再定。

### 2.3 上行音频格式（必须写进实现）

- 采样率/位深/声道**由 provider 决定**（OpenAI Realtime 24 kHz PCM16 mono；DashScope 相似）。
  实现时要**从 provider 设置里读**，不在壳里写死。
- 分片长度上限（例如 100–200 ms）与**节流**：不节流会让 WS 上行挤占同一连接上的命令帧。

## 3. 隐私与能力边界

- **麦克风授权失败要说人话**（`getUserMedia` 抛 DOMException → 已有 `userFacingError` 家族，复用）。
- **零 Provider 不建连接**：按钮可直接置灰 + 一句「还没有配置语音模型」，不发命令。
- **日志与 IPC 不含音频字节**：`send_audio` 的 payload 是 base64，**不许**进日志（本仓已有该纪律）。
- **不提权**：omni 会话只能用与文本回合同一份 prompt 组装（`start` 里已有 context snapshot + cognitive revision）。

## 4. 界面（将来实现时的形状）

- 入口在**对话页**（不是设置页）：她说话的地方，语音就在这里开始。
- active 时显示一行状态（复用 `statusLine` 的位置）+ 两个动作：**打断** / **结束**。
- 结束时**落回对话**：这一通说了什么，要以文本形式留在会话里（否则语音内容对记忆不可见）。
- **未配置**时按钮置灰并说明缺什么（与 P-136「读数要读」同一纪律）。

## 5. e2e 可行性（为什么现在做不到）

- **没有 provider 就没有 active 路径**：真实旅程只能测「未配置 → 拒绝并给出人话」这条负路径。
- 要测 active/interrupt/close，需要一个**本地 stub realtime 服务**（假 WS，按 provider 协议回帧），
  再加一个 `SORA_OMNI_*` 指向它。这等于一条新旅程 + 一个测试服务器，**不是一轮的量**。
- 因此：**在 stub 存在之前，这条线不进 e2e 门**；账本里它们保持「有设计、无入口」。

## 6. 这一片做了什么 / 没做什么

**做了**：把契约写下来；把 P-155 账本里这 4 条从「没有入口的能力」改成「**等设计**：见本文档」
（`USER_FACING_GAP` → `BLOCKED_ON_DESIGN`，账本测试要求文档存在且**点名这四条**）。

**没做**：没有任何 `voice.omni.*` 的壳代码；没有麦克风采集到 PCM 的转换；没有 stub realtime 服务；
没有 e2e；没有量过延迟/带宽。

## 7. 待决（需要产品/工程判断，别猜）

1. **通话与文本回合互斥**的时长：`start` 已互斥，但「通话中收到消息」怎么处理没定（排队？提示？）
2. **通话落库**的形式：整段转录一条消息，还是流式增量？
3. **计费/额度**：omni 走 provider 计费，是否计入 `chat_budget`？
4. **打断语义**：打断是「停止播放」还是「把她的话截断并记下来」？

## 8. 验收判据（将来实现时要能逐条检查）

- [ ] 未配置时按钮置灰并说明缺什么，不发命令；
- [ ] 已配置时 start → active → 上行音频能听到回应（真 provider，人工）；
- [ ] interrupt 立刻静音并保留已说出的文本；
- [ ] close 后回到 idle，且这一通以文本留在会话里；
- [ ] 通话中发文本消息的行为按 §7.1 的决定执行，并有测试；
- [ ] 日志/IPC 里没有音频字节；
- [ ] 一条 e2e 覆盖负路径（stub 就绪后补 active 路径）。

## 9. 来源

- 命令与互斥：`core/src/sora/ipc/handlers/voice.py`（`voice_omni_start/audio/interrupt/close`）
- 采集与回放（壳已有）：`shell/src/composables/useCompanion.ts`（MediaRecorder ✓）、`shell/src/audio/speak.ts`
- 账本：`docs/compose/spec/command-surface-inventory-20261024.md`（P-155 / P-156）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-159