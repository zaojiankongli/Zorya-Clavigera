---
feature: voice-architecture
status: selected-for-validation
updated: 2026-09-16
---

# 语音、TTS 与 Omni 架构 v1

本文是 [架构与技术选型](companion-architecture-v2.md) 的语音专项契约。
默认语音路线是可组合的 ASR -> Companion Core -> TTS；
Omni 是用户自行配置的可选实时会话模式，不是默认依赖。

## 1. 产品决策

- TTS 是正式的一等能力，不只是 M4 的附加播报。
- 初始没有启用的 TTS profile；用户必须自行选择并配置 Provider。
- 内置 Xiaomi MiMo 模板：`mimo-v2.5-tts`、中文音色 `冰糖`。
- “模板”只预填 provider/model/voice，不内置公共 API Key，也不自动连接。
- 截至 2026-09-16，官方标注 MiMo TTS 为**限时免费**，不能承诺永久免费。
- 用户可以配置其他云端或本地 TTS；缺少某个 provider 不阻止文字聊天。
- Omni 没有免费且可验证的默认方案时不启用、不预装；用户自行填写 provider、端点、模型与凭据。
- TTS 与 Omni 都使用同一角色状态、记忆、关系约定与安全工具系统。

## 2. 两种语音模式

### 2.1 Chained Voice，默认

```text
microphone
  -> SpeechRecognizer
  -> transcript
  -> ConversationModel + Companion Context
  -> final text / sentence chunks
  -> SpeechStylePlanner
  -> SpeechSynthesizer
  -> AudioPlayer + lip sync
```

优点是每一层可替换、文字记录可审计、角色核心只有一份。
首版使用按键说话；VAD、回声消除与连续监听后置，但不改变端口。

### 2.2 Realtime Omni，可选

```text
microphone/audio
  -> OmniSessionAdapter
     + Companion Context
     + ToolProvider
     + interruption/cancel
  -> output audio + transcript + tool proposals
  -> AudioPlayer + lip sync
  -> Companion Core commits messages/events
```

Omni profile 必须声明能力：输入/输出音频格式、转录、工具调用、可更新上下文、
打断、最长会话、用量与错误语义。能力不足时设置页禁止相应功能，不凭模型名猜测支持。

Omni 不能直接写 SQLite，也不能绕过工具确认。它产生对话、转录和工具提议，
由 Core 验证并提交。会话启动时取得 `context_revision`；记忆删除、人格更新或关键约定变化后，
支持上下文更新的 provider 收到增量，不支持的 provider 重建会话。

Omni 输出与默认 ConversationModel 是两种互斥的发言路径：
一次 turn 只能有一个 speech authority。Omni 会话中不再让文本模型同时生成另一份回复。
后台记忆抽取可以在 turn 完成后处理已确认 transcript。

## 3. 端口与数据类型

### 3.1 SpeechSynthesizer

```text
capabilities(profile) -> TtsCapabilities
synthesize(request, cancellation) -> AsyncIterator[AudioFrame]
list_voices(profile) -> VoiceDescriptor[]
health(profile) -> ProviderHealth
```

`SynthesisRequest`：

```text
utterance_id
text
voice_id
style_instruction?
sample_rate_preference?
output_format_preference?
character_state_revision
deadline
```

`AudioFrame`：

```text
utterance_id
sequence
pcm_bytes
sample_rate
channels
sample_format
is_final
provider_latency_ms?
```

应用内部播放器只消费归一化 PCM frame。MP3/WAV 或 provider 特有 Base64/SSE
在 adapter 内解码，避免 UI 依赖供应商协议。

### 3.2 VoiceSession

```text
start(profile, context_snapshot, audio_config) -> session
send_audio(frame)
update_context(delta)
submit_tool_result(result)
interrupt()
close()
events() -> AsyncIterator[VoiceEvent]
```

`VoiceEvent` 最少覆盖：input speech state、input transcript、assistant transcript、
audio frame、tool proposal、usage、error、session ended。

### 3.3 Profile

```toml
[voice]
mode = "chained" # chained | omni
tts_profile = ""
asr_profile = ""
omni_profile = ""
auto_play = true
barge_in = true

[tts.templates.xiaomi-mimo]
provider = "xiaomi_mimo"
base_url = "https://api.xiaomimimo.com/v1"
model = "mimo-v2.5-tts"
voice = "冰糖"
credential_ref = "keyring:mimo-api-key"
stream = true
format = "pcm16"
sample_rate = 24000
text_optimization = false

[omni.profiles.example]
provider = "openai_compatible_realtime"
base_url = ""
model = ""
credential_ref = ""
input_format = "pcm16"
output_format = "pcm16"
```

设置 UI 不允许编辑原始 JSON 作为唯一方式。通用字段用表单，
provider 特有参数可放高级配置，并在保存前运行 capability/health probe。
凭据只保存 keyring 引用，不写进 `config.toml` 或日志。

## 4. MiMo TTS 内置模板与适配器

`XiaomiMimoTtsAdapter` 独立于聊天模型 adapter。即使二者都可使用 OpenAI Python SDK，
也不共享“模型能力完全兼容”的假设。

用户从模板创建 profile 后的请求规则：

- 地址：`https://api.xiaomimimo.com/v1/chat/completions`。
- 模型：`mimo-v2.5-tts`。
- `assistant` 消息承载要朗读的精确文本。
- 可选 `user` 消息只承载语音风格指令，不放完整记忆、关系摘要或隐私上下文。
- `audio.voice = "冰糖"`。
- 流式使用 `pcm16`，24 kHz、单声道 PCM16LE。
- `optimize_text_preview = false`。TTS 不得擅自润色或重写已经确定的角色台词。
- SSE 中的 Base64 音频增量在 adapter 解码，并转换为有序 `AudioFrame`。
- 取消时关闭 HTTP stream，之后到达的 frame 由 `utterance_id` generation 丢弃。

MiMo 的音色设计和音色克隆作为同一 provider 的额外 capability：

- `mimo-v2.5-tts-voicedesign` 与 `mimo-v2.5-tts-voiceclone` 不冒充低延迟流式。
- 音色设计默认保持 `text_optimization = false`；如用户开启，UI 明确展示最终播报文本，
  该文本不能反写为角色原始回复。
- 音色克隆样本会发送给所配置的服务，必须单独确认数据去向。
- 克隆音频只接受用户有权使用的素材；应用保存来源、授权说明与删除入口。
- voice sample 不进入普通日志、记忆索引或云备份。

模板音色不是人格不可变身份。用户切换 provider/voice 后，
角色连续性保持不变；可以将音色偏好作为设置，不写成“她突然变成另一个人”。

## 5. 情绪到语音的映射

角色文本先确定，`SpeechStylePlanner` 再根据当前状态产生最小风格指令：

```text
emotion label + arousal + fatigue + relationship tone + sentence function
  -> provider-neutral SpeechStyle
  -> provider adapter instruction/tags
```

`SpeechStyle` 使用有限字段：pace、energy、warmth、tension、volume、pause profile，
以及最多一条自然语言补充。不要把 PAD 数值、隐私记忆或内部分析原样发给 TTS。

风格映射有稳定默认值并可关闭。模型生成的括号文本不能自动视为 TTS 控制标签；
只有受信的 planner 可以插入 provider 标签，避免用户文本或引用内容劫持发音。
唱歌、角色模仿和极端情绪不由普通对话自动触发。

## 6. 播放、打断与 Live2D

音频只有一个 `AudioPlaybackCoordinator`：

- 按 `utterance_id + sequence` 排序，维护短预缓冲。
- 新用户发言、停止按钮或 barge-in 递增 playback generation。
- 老 generation 的网络 chunk 即使晚到也丢弃。
- TTS 失败时保留文字回复，并允许针对同一文本重试或切换 profile。
- 不自动从付费 provider 切到另一个 provider，除非用户配置了明确 fallback 顺序和费用策略。
- 缓存仅存确定文本的音频，并以 provider/model/voice/style/text hash 为键；
  私密文本默认不做长期音频缓存。

Live2D 口型首版从 PCM 包络/RMS 驱动；provider 将来若提供 viseme/timestamp，
可通过 `LipSyncTrack` 扩展。口型时间线是表现数据，不写入角色记忆。

## 7. 费用、隐私与故障

- 设置页显示 provider 当前公开的计费状态、最后核查日期和官方入口；
  “限时免费”到期后不静默继续大量调用。
- 提供每日音频字符/token/请求用量和可配置预算；provider 不返回费用时只展示可核实用量。
- 语音自动播放可以关闭；深夜/会议/勿扰模式默认只显示文字。
- 云 TTS 只发送最终播报文本与最小风格指令。
- Omni 可能发送连续音频，启用前明确提示数据流向、监听范围与停止方式。
- 凭据错误、配额用尽、网络断开时角色关系和情绪不发生负面变化。
- TTS 不可用时降级为文字；Omni 不可用时只在用户明确配置了 chained fallback 时切换。

## 8. 验收矩阵

| 场景 | 验收 |
|---|---|
| MiMo 模板 | 选择模板并填 Key 后能用冰糖流式播放；未选择时不连接；Key 不写配置和日志 |
| 精确文本 | 播放文本与角色最终回复一致，默认不被 TTS 润色 |
| 情绪表达 | 同一句在不同受控 style 下有可辨区别，但文本不变 |
| 长回复 | 按语义句分块，保持顺序，不重复、不漏句 |
| 打断 | 用户开口后旧音频停止，晚到 chunk 不再播放 |
| Provider 切换 | 切换到自定义 TTS 后角色记忆/关系不变 |
| MiMo 配额/免费变化 | 显示错误或预算提醒，文字对话继续 |
| 音色克隆 | 使用前确认上传；删除后本地样本和 provider 关联按能力处理 |
| Omni 未配置 | UI 显示可选但不尝试连接、不下载模型、不产生费用 |
| Omni 已配置 | 能力探针通过才允许启用；工具仍走 Core 授权 |
| Omni 断开 | transcript 已确认部分入库，未确认音频不伪造成完整消息 |
| 勿扰模式 | 仍生成文字，不自动播音；主动消息遵守勿扰 |

## 9. 一手资料

核查日期：2026-09-16。

- [MiMo-V2.5-TTS 使用指南](https://mimo.mi.com/docs/zh-CN/quick-start/usage-guide/audio/speech-synthesis-v2.5)
- [MiMo TTS OpenAI 兼容 API](https://mimo.mi.com/docs/zh-CN/api/audio/tts)
