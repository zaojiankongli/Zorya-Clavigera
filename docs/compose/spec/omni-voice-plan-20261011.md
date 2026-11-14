# Omni 语音会话接入：计划与切片设计（2026-10-11）

状态：**P1+P2 全部实现并验证（2026-10-11）**——chat 形态与 Realtime WS
双阶段落地；模型来源=配置驱动（原端点或任意兼容端点切换）；决策模型在
独立端口不占 omni 槽位。验证见 §8。
触发来源：用户方向指示（2026-10-11）「我还想接入 omni 模型，你也可以支持一下」。
上游规格（产品侧已有契约，本片不重发明）：
`docs/spec/voice-architecture-v1.md` §2.2/§3.2/§3.3、
`companion-architecture-v2.md` ADR-07、`desktop-companion-revival.md`。

## 0. 调研结论（子代理核证，来源在文末）

- **chat 形态（REST）是公共抽象**：OpenAI gpt-4o-audio-preview 与阿里
  DashScope Qwen-Omni **同构**——`messages[].input_audio{data,format}` +
  `modalities:["text","audio"]` + `audio{voice,format}` →
  `choices[0].message.audio{data,transcript}`（Qwen 要求 `stream:true`，
  SSE `delta.audio.data`）。一个适配器吃两家。
- **Realtime 形态（WebSocket）是另一族**：OpenAI Realtime 与 GLM-Realtime
  事件名高度镜像（`input_audio_buffer.append`/`response.audio.delta`/
  `conversation.item.input_audio_transcription.completed`），pcm16/24kHz/
  mono，全双工+打断原生。
- **输入转写**：chat 形态**拿不到用户语音的 transcript**（`audio.transcript`
  只是助手侧）；Realtime 形态原生有输入转写事件。
- vLLM 自托管 Qwen3-Omni 只支持音频进文本出（talker 不在 serve 路线）。
- 延迟/成本：Qwen3-Omni 首包 211–234ms；OpenAI Realtime audio
  $32/$64 per 1M tokens；GLM-Realtime 0.18–0.3 元/分钟。

## 1. 产品定位（规格原文是本片的宪法）

规格已经把 Omni 的形状定死了，本片只是**把契约落成代码**：

1. **可选、自配置、默认关闭**：无 key 不连接不下载（ADR-07）。
2. **`VoiceSession` 端口**（voice-architecture §3.2）：start/send_audio/
   update_context/submit_tool_result/interrupt/close/events()，
   `VoiceEvent` 覆盖 input speech state / input transcript / assistant
   transcript / audio frame / tool proposal / usage / error / session ended。
3. **Omni 与文本模型互斥的发言权**：一次 turn 只有一个 speech authority
   （§2.2）——Omni 会话中不让文本模型同时生成第二份回复。
4. **Omni 不直接写库、不绕工具确认**：产生对话/转录/工具提议，Core
   验证并提交。
5. **能力探针先于启用**（ADR-07）：profile 声明能力，探针通过才允许开。

## 2. 分层判定：两条路线，先做哪条

| 路线 | 形态 | 打断 | 输入转写 | 复杂度 | 判定 |
|---|---|---|---|---|---|
| A. chat-completions 语音（omni-via-chat） | REST，一问一答 | 无原生（轮次级） | **无**（需本地 ASR 补） | 低 | **本片做**（阶段一） |
| B. Realtime WebSocket 会话 | 全双工 | 原生 | 原生 | 高（WS 生命周期/背压/重连） | 阶段二，独立切片 |

**为什么 A 先行**：Sora 现有语音链路是「按键录音 → ASR → 文本回合 →
TTS 队列」（chained mode），omni-via-chat 恰好嵌进这条链：ASR 与
omni chat 调用解耦，TTS 由 omni 的 audio-out 替代。它把「omni 模型的
语音理解+语音生成能力」先接进来（用户诉求的本体），而 WS 全双工的
实时性是第二层收益。且 chat 形态一码吃 OpenAI/Qwen 两家（DashScope
compatible-mode），GLM 走 Realtime 留阶段二。

**模式互斥（§2.2）的落法**：`VoiceSession` 在阶段一是**回合级**的——
`voice.mode=omni` 时 RunController 的模型流换成 OmniVoiceModel
（ConversationModel 协议的一个实现：system+history 进 chat audio 请求，
audio+transcript 出），文本 TTS 链自动跳过（模型已给音频）。speech
authority 互斥由此结构性成立：一个 turn 要么流式文本模型要么 omni，
由 mode 决定，不存在并存路径。

## 3. 阶段一切片（本片实现范围）

### 3.1 端口与适配器（core/src/sora/ports/omni.py 新文件）

```text
OmniSettings（env>provider-env：SORA_OMNI_BASE_URL/MODEL/API_KEY/VOICE）
OmniModel(ConversationModel 协议)：
  - stream(system, history, user_text, tools=None)
    → ModelChunk(text=transcript, audio_base64=..., done=True)
  - 音频进（可选增强，阶段一只用文本进）：voice_input(history) 重载
  audio_encoding/sample_rate 属性（wav/24000，随 format 配置）
DisabledOmni：未配置即不连接（零 Provider 默认）
build_omni()：settings 缺一即 Disabled
```

- **请求形态**（OpenAI/DashScope 公共）：messages 含 system+history+
  user，`modalities:["text","audio"]`，`audio:{voice,format}`；
  DashScope 需要 `stream:true`——适配器统一走 SSE（OpenAI 也支持），
  `delta.audio.data` 增量拼接 + `delta.audio.transcript` 拼接。
- **ModelChunk 扩展**：加可选 `audio_base64: str | None`（协议包
  packages/protocol 同步字段；老消息不带此字段=纯文本，向后兼容）。
- 密钥纪律：Authorization 头，不进 URL/日志；provider-env 白名单
  SORA_OMNI_*（Rust ALLOWLIST 18→22）。

### 3.2 会话编排（互斥发言权）

- `SORA_VOICE_MODE=omni`（默认 chained）+ `SORA_MODEL_PROFILE` 指向
  omni 模型时：RunController 用 OmniModel；回合产物 = transcript 落
  消息行（既有链路，记忆抽取照常）+ audio_base64 随
  `conversation.delta` 发壳播放（壳 speak.ts 播 wav，跳过 TTS 调用）。
- 转录即消息：omni 的 assistant transcript 走**既有**消息持久化与
  记忆抽取管线——Omni 不直接写库的规格由「Core 像消费文本模型一样
  消费 omni 输出」结构性满足。
- 工具：阶段一 omni 回合**不带工具**（tools=None；工具提议是
  VoiceSession 阶段二的能力，规格的事件面里才有 tool proposal）。
- 打断：既有 cancel() 链不变（回合级）；omni 音频播放沿用壳的
  playback generation 令牌（11.7 已有）。

### 3.3 状态与配置面

- PROVIDER_STATUS `omni` 位：settings 齐 → configured（status.py）。
- voice.profiles 列表加 `omni-chat` 项（requires_key=True）；壳设置页
  下阶段接（本片先 IPC 可见）。
- AGENTS.md 环境变量表补 SORA_OMNI_*。

### 3.4 明确不做（阶段二队列，写明触发）

- Realtime WS 会话（OpenAI Realtime/GLM-Realtime 事件协议、全双工、
  原生打断、输入转写事件）——等阶段一实测证明 omni 体验值得实时化。
- 能力探针 UI（§3.3 的 probe 流程）——阶段一以「配置齐+一次 dry-run
  调用成功」作为探针的命令行形态。
- 音色克隆/多音色管理（voice-architecture §4 的 MiMo 专节）。
- vLLM 自托管（serve 路线无音频出，等 vllm-omni 成熟）。

## 4. 测试与验收

- 适配器单测（mock transport）：请求形状（input_audio/modalities/audio
  三要素）、SSE delta 拼接（audio.data 多块+transcript）、token 不进
  URL、非 200 错误语义、Disabled 不连接。
- 编排测试：omni 模式下 transcript 进消息行、audio_base64 进 delta、
  TTS 链不被调用（互斥发言权断言）、chained 模式行为与现状逐字节一致
  （回落诚实性）。
- 协议：packages/protocol fixtures 加 audio 字段例（TS 侧可选字段）。
- 全量 pytest + ruff + pnpm build（改了协议/壳侧）。
- 未做实测（如实记录）：真实 DashScope/OpenAI 端点冒烟——等用户配
  key，切片 [S7] 留人工清单（同 11.7 的 ASR 清单模式）。

## 5. 阶段二预告（不立项，只记形状）

`OmniSessionAdapter`（voice-architecture §3.2 全端口）：WS 生命周期、
`input_audio_buffer.append` 帧、server_vad、打断事件、
`update_context(delta)` 挂 memory_revision、tool proposal 走既有
审批链。GLM-Realtime 与 OpenAI Realtime 事件名镜像度高，一个适配器
两家。触发条件：阶段一上线后用户实测想要实时打断与连续对话。

## 6. 调研来源

- OpenAI audio chat：platform.openai.com/docs/guides/audio-speech-to-speech；
  Simon Willison 实测响应（simonwillison.net/2024/Oct/18/openai-audio/）；
  API reference（developers.openai.com .../completions/methods/create）
- Realtime：learn.microsoft.com/en-us/azure/ai-foundry/openai/how-to/realtime-audio；
  openai-python realtime 示例（SAMPLE_RATE=24000）
- Qwen-Omni：alibabacloud.com/help/en/model-studio/qwen-omni（请求/响应
  JSON 原文、stream:true 硬性、24000Hz/16bit/mono）
- vLLM：github.com/QwenLM/Qwen3-Omni README（仅 thinker；talker 需
  vllm-omni）
- GLM-Realtime：docs.bigmodel.cn/cn/guide/models/sound-and-video/glm-realtime
- 计价：openai.com/index/introducing-gpt-realtime/；arxiv.org/abs/2509.17765

## 7. 细化实现计划（[S2]，逐文件；2026-10-11 用户确认「都做」后定稿）

模型来源决策（用户口径）：**一切由配置决定**——`SORA_MODEL_PROFILE=omni-compatible`
+ `SORA_OMNI_BASE_URL/MODEL/API_KEY/VOICE`（env>provider-env.json，DPAPI 加密后写入磁盘，
Rust 白名单注入）。指向 DashScope/OpenAI/任意兼容网关都可以，切换=换配置不改代码。
决策模型（Clef/Jev 类）已在 ports/decision.py 独立端口，与本片互不占用。

### P1 · omni-via-chat（回合级，嵌进现有语音链）

1. `core/src/sora/ports/model.py`：ModelChunk 加 `audio_base64: str | None = None`
   （可选字段，老 chunk 不带=纯文本，向后兼容）；OpenAICompatibleModel 不动。
2. `core/src/sora/ports/omni.py`（新）：
   - `omni_settings_from_env()`（三要素齐才启用，voice/format 可选默认）
   - `OmniChatModel(ConversationModel)`：SSE 流式（OpenAI/DashScope 公共形态；
     DashScope stream:true 硬性→统一 SSE）；拼接 `delta.audio.data` 与
     `delta.audio.transcript`；终 chunk `ModelChunk(text=transcript,
     audio_base64=..., done=True)`；`supports_tools=False`（阶段一无工具）；
     错误走 ModelProviderError（不泄响应体/URL/密钥）
   - `DisabledOmni`：settings 缺一即 build_model 回 OfflineModel（不连接）
   - `audio_encoding="wav"`、`audio_sample_rate=24000` 属性（壳播放用）
3. `model_profiles.py`：PROFILES 注册 `omni-compatible`（requires_key=True，
   capabilities 不声明 limits/usage——SSE usage 形态按 provider 而异，
   不假装）；`build_model` 分支。
4. `runs.py`：模型流终 chunk 带 `audio_base64` 时，`conversation.delta`
   done 载荷加 `audio_base64/encoding/sample_rate` 字段（可选字段，
   文本模型路径不带——逐字节不变）。
5. 壳 `useCompanion.ts`：delta(done) 载荷带 audio_base64 时直接
   `playPcmAudio`（speak.ts 已有 WAV 包装），并把 message id 记入
   `spoken`——**TTS 链结构性跳过=互斥发言权**；不带字段的回合照旧走
   voice.speak（chained 回落，行为不变）。
6. status.py：`SORA_OMNI_*` 齐且 profile=omni-compatible → omni=configured；
   Rust ALLOWLIST 18→22（SORA_OMNI_BASE_URL/MODEL/API_KEY/VOICE）。
7. AGENTS.md 环境变量表。

验收：mock transport 测请求三要素/SSE 拼接/token 不进 URL/错误语义/
Disabled 不连接；编排测试（RecordingModel 双形状）断言 delta done 载荷
两形态；壳 `pnpm build` 过；chained 全量行为不变（既有测试零改动通过）。

### P2 · Realtime WS 会话（voice-architecture §3.2 全端口）

1. `core/src/sora/ports/omni_realtime.py`（新）：
   - `OmniRealtimeSession`：websockets 库（uv.lock 已有）；URL/事件协议
     按 OpenAI Realtime（GLM 镜像，config 可换 base_url/ws_path）；
     `connect()` 先 `session.update`（voice/input pcm16/output pcm16/
     input_audio_transcription 开）；认证=Authorization 头（token 不进
     URL——与 ADR-06 同纪律）
   - 事件→VoiceEvent（dataclass，对齐规格枚举）：input_speech_started/
     stopped、input_transcript（completed 事件）、assistant_transcript
     （audio_transcript.delta 拼接）、audio（response.audio.delta base64
     pcm16/24k）、usage（response.done）、error、session_ended；
     事件名新旧两套都监听（output_audio.delta 新命名）
   - `send_audio(bytes)`→`input_audio_buffer.append`+`commit`；
     `interrupt()`→`response.cancel`；`close()` 干净关停
   - `OmniRealtimeConnector`：工厂+健康（连接失败→不可用，不伪装）
2. IPC：`voice.omni.start/send_audio/interrupt/close`（CommandType+
   protocol envelope.ts 同步；事件经既有 emit 广播 `voice.state`）；
   transcript 确认后走**既有** conversation.send 写入数据库（Omni 不直接写库
   ——Core 像消费键盘输入一样消费确认的 transcript）。
3. 工具提议（规格事件面有 tool proposal）：阶段二先**不开**——WS 会话里
   出现工具调用事件时记 usage/日志并跳过，不冒充支持（诚实边界写进
   文档；接审批链是后续片）。
4. 壳：设置页 omni profile 表单不做（本片 IPC 面）；共处面板后续接。

验收：mock WS（内存对）测事件序列/打断/关停/认证头；真实端点冒烟
[S7] 人工清单（同 11.7 模式，等用户配 key）。

### 执行顺序

P1 全绿（含全量）→ 提交 → P2 全绿（含全量+pnpm build）→ 提交 →
文档 [S3]/[S4] 回填。任何一步的既有测试红=停下先证伪（是既有还是引入）。

## 8. 实现记录与验证（[S3]/[S4]，2026-10-11）

P1（chat 形态）与 P2（Realtime WS）同批完成，§7 的文件清单全部落地，
外加实现中发现并修掉的一个真缺陷与两处固定点更新：

- **壳侧双重包装缺陷（实现中发现）**：首版直接复用 `playPcmAudio`，
  它会把字节当裸 PCM 再包一层 WAV 头——omni 返回的已是完整 WAV，
  双重包装必然损坏。新增 `appendEncodedUtterance`/`playEncodedAudio`
  （与既有生命周期完全一致：analyser 口型、playback generation、
  barge-in），omni 路径播编码字节不再包头。
- **固定点更新两处**：`test_active_run_protocol` 壳侧 done 分支形状固定
  （`if (p.done)` 由单行改块形式，语义不变）；协议 envelope 由
  `scripts/generate_protocol.py` 重新生成（voice.omni.* 四命令）。
- **P2 实现细节**（§7 之外的自由度记录）：`update_context` 用
  `conversation.item.create` system 消息承载（OpenAI/GLM 公共面）；
  助手转写 delta 与 done 双事件都归一（done 的完整文本去重后下发）；
  function-call 事件 log+skip（stage-3 边界，不假装支持工具）；
  IPC 事件泵把 audio/usage/error 广播为 `voice.state`，确认的输入
  转写经 `ctx.runs.send` 走正常会话管线——「Omni 不直接写库」由
  结构满足。
- Verification：`tests/test_omni_voice.py` 12 用例（请求三要素/SSE
  audio+transcript 拼接/token 不进 URL 且错误串不带密钥/空流=协议错误/
  omni 回合 done delta 带音频三元组/文本回合 done delta 逐字节不变/
  WS session.update 形状/事件翻译全类/interrupt=cancel/function-call
  不出面/settings 门控）。全量 **1922/10/3** exit 0；ruff 全绿；
  `cargo check` 过（白名单 22 项）；`pnpm build` 过；协议再生成无漂移。
- **复审抓到并修掉的双发言权缺陷（2026-10-11 第二批）**：首版泵在
  input_transcript 时调 `ctx.runs.send`——但 session.update 的
  `create_response:true` 让实时模型自己应答，一句话会得到两份回复，
  违反 §2.2 互斥发言权。修法：`RunController.commit_external_exchange`
  （新）——会话内确认的输入+助手转写**配对提交**：两条消息行 + 同一
  统一认知抽取（_commit_user_turn）+ H3 围栏清洗 + conversation.message
  广播，但**绝不启动模型流**；session 暴露 `_assistant_done`/
  `_assistant_transcript` 交换边界（response.created 复位、transcript
  done 置位）。新增测试 4 条（写入数据库+抽取+零模型调用/空输入拒绝/围栏
  清洗/done 边界），全量 **1931/10/3**。
- **未做实测（如实）**：真实 DashScope/OpenAI/GLM 端点冒烟——等用户配
  key；[S7] 人工清单模式（同 11.7 ASR）。fixture 调试中发现并修正过
  一处 fixture JSON 括号缺陷（适配器无恙），过程如实记录。
