---
feature: chained-voice-first-vertical
status: in-progress
updated: 2026-09-27
roadmap: 11.7
---

# 11.7：实际音频与同一角色对话 — 首个链式纵向

## [S1] Problem

ADR-07 的链式路线（按键录音 → ASR → 同一对话核心 → 分句 TTS → 播放）里，
MiMo TTS 适配器和 `SpeechRecognizer` 协议早已存在，但整条链没有通：

- 没有任何 `SpeechRecognizer` 实现，ASR 停留在 `disabled`；
- 壳没有录音入口（只有本地探针），语音无法变成对话；
- TTS 是整段合成，长回复只有一次播放机会，打断没有队列语义；
- 播放 owner 分散：`playPcmAudio` 每次调用即抢占，没有顺序队列。

本片打通首个纵向：按键录音 → `voice.transcribe` → 同一 `conversation.send`
→ `voice.speak queue:true` 分句合成 → 壳内单一 utterance 队列顺序播放。

## [S2] Design

### ASR 适配器（core/src/sora/ports/voice.py）

- `asr_settings()`：`SORA_ASR_API_KEY / SORA_ASR_BASE_URL / SORA_ASR_MODEL`
  （环境 → provider-env.json，与其它 Provider 同源同优先级；缺一即 None）；
  `SORA_ASR_LANGUAGE` 默认 `zh`；
- `OpenAICompatibleRecognizer`：POST `{base}/audio/transcriptions`
  multipart（file/model/language/response_format），transport 可注入供
  离线测试；401/无 text 等错误带 `asr_gateway_error <code>`；
- `build_recognizer()` + `transcribe_or_decline()`：未配置返回 disabled
  适配器并如实报 `asr_disabled`，绝不假装转写（零 Provider 约束）。

### IPC

```text
voice.transcribe -> voice.state {ok, transcript, profile_id | error}
voice.speak {queue:true} -> voice.state {queued, segments:[…]}
```

`voice.speak` 不带 `queue` 时保持旧的单段形状，壳既有自动朗读不破坏。

### 分句队列（Core 侧切分，壳侧排队）

- `split_into_utterances()`：`。！？!?；；\n` 结束一句；短句合并至
  `max_len=80` 字，长句保持完整；拼接回原文本不丢字；
- `speak_utterance_queue()`：逐句 `speak_or_decline`，`utterance_id` 带
  `-<index>` 后缀；单句失败只影响该段（error 落在该段）。

### 壳侧（唯一播放 owner）

- `speak.ts`：`appendUtterance()` 把段加入队列顺序播；`stopSpeaking()`
  同时停当前段并取消所有排队 resolve——打断/新回合/取消全部走这一个入口；
- `useCompanion.ts`：`startTalk()` MediaRecorder 采音（webm/opus）；
  `stopTalkAndSend()` 停录 → base64 → `voice.transcribe` → 转写结果走
  **既有 `sendChat()`**（同一 Core 对话路径、同一 run/cancel/持久化语义）；
  `cancelTalk()` 丢弃录音；自动朗读改为按消息排空一个 utterance 队列；
- `ChatPane.vue`：说话按钮（录音中红点脉冲 + `正在识别…` 状态）。

## [S3] Scope / Out of Scope

### In scope

- ASR 适配器 + `voice.transcribe` IPC + `asr` provider 状态；
- 分句合成（queue 模式）与逐段错误语义；
- 壳按键录音 → 转写 → 同一对话；utterance 队列顺序播放与统一打断；
- 离线 contract 测试（注入 transport，不触网）。

### Remaining out of scope

- 本地 ASR（faster-whisper worker）、VAD、回声消除、连续监听；
- 口型/lip-sync 与 speaking 生命周期（依赖 11.8 AvatarRenderer）；
- 打断时取消进行中的 TTS 生成（当前只清播放队列）；
- 真实 ASR provider profile 验收与试听清单（需要真实 Key 与麦克风环境）。

## [S4] Files

- `core/src/sora/ports/voice.py`（ASR 适配器 + 分句队列）
- `core/src/sora/ports/status.py`（`asr` 状态）
- `core/src/sora/ipc/server.py`（recognizer + `voice.transcribe` + queue 模式）
- `core/src/sora/protocol/messages.py` + `packages/protocol/src/envelope.ts`
- `shell/src/audio/speak.ts`（utterance 队列）
- `shell/src/composables/useCompanion.ts`（按键录音 + 队列朗读）
- `shell/src/components/ChatPane.vue`（说话按钮）
- `tests/test_chained_voice.py`（9 项）

## [S5] Verification

```text
tests/test_chained_voice.py: 9 passed
（设置解析/零 Provider、multipart 与鉴权头、网关错误码、空音频拒绝、
 分句合并不丢字、逐段失败隔离、IPC 转写往返、坏 base64 拒绝）
shell_build.py: SHELL_BUILD_OK
e2e_memory.py: 8 steps PASS（按钮在面板中，未配置 ASR 时链路沉默降级为文字）
```

### 已知边界

- 真实 ASR provider 的听写验收需按 [S7] 清单人工执行，完成前 11.7 保持
  「进行中」；
- 打断的生成层边界见 [S6]：取消的是未播放段，非网络请求本身。

## [S6] Barge-in 联动与打断语义（2026-09-27 第二增量）

ADR-07 要求「打断时取消生成/TTS、清空播放器队列，后到的旧 utterance 数据
不再播放」。MiMo 网关没有流式接口——合成请求一旦发出就会整段返回，因此
本增量的打断语义分两层，且如实记录边界：

- **播放层（已实现）**：`stopSpeaking()` 同时停止当前段并取消所有排队段
  的 resolve；`conversation.cancel`（停止回应按钮）现在也会调用它——
  打断运行即打断语音；
- **队列代际（queueToken）**：每个 utterance 队列持有代际令牌；新回合
  开始朗读或任何清队都会更换令牌，旧队列在段与段之间检查令牌，发现过期
  立即让位——「后到的旧 utterance 数据不再播放」由此保证；
- **生成层边界（如实记录，非遗漏）**：段在 `voice.speak queue:true` 一次
  调用内已全部合成完毕（网关整段返回），壳侧无从取消网络请求；取消的是
  「尚未播放的段」。若要真正取消进行中的合成，需要逐句发起合成（牺牲
  延迟）或换流式 TTS profile，列为后续 profile 层工作。

同时修一处打断死角：此前 `sendChat`（新回合）与 `cancelTalk` 已清队，但
「停止回应」按钮只取消运行不清语音——现在 `cancel()` 先 `stopSpeaking()`
再发 `conversation.cancel`。

## [S7] 真实 ASR 听写/试听验收清单（人工步骤）

自动化测试只覆盖离线 contract；真实链路验收需人工按此清单执行并记录，
全部通过才能把 11.7 链路写成真实环境验收：

**前置**：设置 → 自定义 Provider 配置 填入
`SORA_ASR_API_KEY / SORA_ASR_BASE_URL / SORA_ASR_MODEL`（whisper 兼容
端点）；确认设置页「对话」显示非「离线」、健康页 `asr=configured`；
麦克风就绪（可用音频探针预检）。

1. 点击说话按钮 → 浏览器请求麦克风授权 → 授权后红点脉冲；
2. 朗读「今天天气不错」≥1.5 秒 → 再点按钮结束；
3. 「正在识别…」出现后消失，输入框上方/对话区出现与语音一致的用户消息；
4. 助手回复流式完成后（开启自动朗读且 TTS 已配置）按句播放，句间无重叠；
5. 播放中点击「停止回应」：语音立即静默、运行取消、消息标记已停止；
6. 播放中直接发新消息：旧队列立即静默，新回复的队列正常播放；
7. 录音中点击刷新/取消路径：不产生用户消息、不发送转写请求；
8. 断网状态录音发送：错误横幅提示、不产生用户消息、界面不卡死；
9. 以上 1-8 在主窗各一遍；录音文件不写磁盘（Content-only 检查临时目录）。

记录格式：步骤号 / 通过与否 / 失败现象（不含转写正文）。清单全部通过前，
master plan 中 11.7 保持「进行中」。
