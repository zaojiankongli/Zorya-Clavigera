---
feature: persona-voice-polish
status: delivered
updated: 2026-09-26
branch: master
commits: working tree (uncommitted at time of writing)
---

# Persona 提示词人味化 + 语音链路闭环 + 语音状态显示修正

## Report

**What was built** —

1. **Persona system prompt 重写**（`core/src/sora/persona/assembly.py`）：
   - 旧提示词是"契约体"（身份一句 + 约定列表 + 运行模式），没有任何说话风格约束，
     模型回复呈典型 AI 腔且一律单段。
   - 新增 style 槽：像发消息一样说话（短句/口语）；想说多件事时分 **2~3 个自然段**，
     一段一事、段间空行，简单寒暄只回一两句；禁列表/编号/标题/加粗与
     「作为一个AI」「希望这能帮到你」类腔调；有自己的情绪立场；对方低落时先接情绪。
   - 硬约束原样保留（未配置明说「没有」、不把离线说成云模型、不宣布 Shared Episode）。
   - 称呼行改为可检索锚点 `对方的称呼：「{nickname}」`（旧锚点 `用户称呼：` 的
     断言与 eval 检查同步更新）。
2. **语音从"配置了也不出声"变为闭环**：
   - `speak_or_decline`（`ports/voice.py`）此前把合成 PCM 丢弃、只回 `bytes` 字节数，
     壳层永远拿不到音频。现在返回 `audio_base64` + `encoding`(pcm_s16le) +
     `sample_rate`(24000，m3 WAV 探针实测值，`MiMoTTSTemplate.audio_sample_rate`)。
   - 新增 `shell/src/audio/speak.ts`：PCM16 单声道包 WAV 头播放，单一播放实例。
   - `useCompanion` 在 assistant 消息 `status === "complete"` 且
     `health.providers.tts === "configured"` 时自动 `voice.speak` 朗读；
     历史快照回放的消息标记为已读不朗读；用户发送新消息立即停播；页脚按钮静音
     （localStorage 持久化）。错误占位回复（「（模型网关错误…」）不朗读。
3. **语音状态显示修正**（`shell/src/App.vue` + `ports/status.py`）：
   - 设置页此前直接显示原始英文值 `disabled`/`configured`；页脚在已配置时仍显示
     「语音待配置」。现在：未启用 / 已设 API Key，未开启语音档位 / 已启用·回复后自动朗读。
   - `resolve_provider_status` 新增 `tts = "needs_profile"`：只设了
     `SORA_MIMO_API_KEY` 而未设 `SORA_VOICE_PROFILE=mimo-tts-template` 时可区分
     "差一步"与"完全没配"（仍不连接，零 Provider 语义不变）；设置页给出缺失项提示。
4. **随提示词变长修正的预算型测试/评测**（persona 提示词进入 base token 成本）：
   - `tests/test_runtime_context_trace.py` 压力预算 110→180（base+policy+important
     ≈171 须保留、+noise ≈193 须丢弃，180 居中）。
   - `evals/runtime_memory_lifecycle_v1.json` LIFE-04 `context_max_tokens` 128→175，
     dataset version 2→3（`evaluation_data.py` 允许表与 `evaluation.py` catalog 同步）。
   - `tests/test_runtime_timing.py` 首阶段断言更新为 `run.preparation`（WIP 已有意
     新增该阶段，测试过时，属预存失败，本次一并修正）。

**关键发现（诚实记录）** —

- 语音"显示未配置"有两个独立来源：壳层把原始状态值当文案显示；以及配置本身需要
  **两个**环境变量同时存在，只设 Key 时此前与"没配"不可区分。
- 语音此前配置成功也不会出声：`speak_or_decline` 丢弃音频本体，壳层也从没调用过
  `voice.speak`。本次两端各补一半才成闭环。

**未做（明确声明）** —

- 未用真实 MiMo Key 实测出声（仅适配器单测 + 契约字段）；首次真机播放请听感确认
  采样率 24000 与音色。
- 冻结 exe、干净机、签名未验证。
- 打断合成（说话中途发消息只停播放、不取消进行中的合成请求）留待后续切片。
- 2026-09-26 追加：人格文本已收束进静态 `PersonaProfileRegistry`（conversation-v1，
  含 A/B 基线 conversation-v0）；对话质量的结构化评测见
  [persona-dialogue-quality-20260926]（docs/plans/2026-09-26-persona-dialogue-quality.md
  执行切片），语音真机人工验收清单见 persona-voice-acceptance-20260926。

## Verification

- `uv run ruff check src ../tests scripts`：All checks passed
- `uv run pytest -q`：**776 passed**（含本次新增
  `test_provider_status_flags_tts_key_without_voice_profile`、
  `test_speak_success_returns_audio_for_shell_playback`；修复 3 处预存失败：
  stage registry 顺序、context trace 预算、lifecycle eval 预算）
- `uv run python scripts/eval_runtime_memory_lifecycle.py`：RUNTIME_MEMORY_LIFECYCLE_OK 5/5
- `pnpm build`：通过（含类型检查）
- `uv run python scripts/e2e_memory.py`：**SHELL_E2E_OK（6 步全过）**。修复了
  e2e 自身的预存启动失败：vite 8 把 Local URL 的端口数字包进 ANSI 颜色码
  （`http://127.0.0.1:\x1b[1mPORT\x1b[22m/`），`matchOutput` 的 URL 正则永远
  匹配不上、30s 必超时；现在匹配前剥离 ANSI 转义
  （`shell/e2e/memory.e2e.mjs`）。
- `uv run python scripts/tool_reliability.py`：TOOL_RELIABILITY_OK（eval 脚本锚点改动后复跑）
- `uv run python scripts/doc_claims.py`：DOC_CLAIMS_OK

## [S1] Problem

用户实测反馈四项：回复"完全像 AI"、永远只回一段话、配置了语音界面却显示未配置、
设置相关界面存在加载异常。

## [S2] Design

- 风格约束进 persona 提示词（唯一注入点，记忆/策略条目仍由 context builder 追加）；
  不在壳层做任何回复后处理。
- 语音走既有 `voice.speak` 协议命令，Core 返回音频本体，播放权在壳层；
  muted 是纯表现层状态（localStorage），不进 Core。
- 状态显示只做"翻译"不做语义：`needs_profile` 由 Core 判定（单一事实源），壳层只映射文案。

## [S3] Out of Scope

- ASR（语音输入）、分句流式 TTS 队列（m3 已列为语句队列层职责）、
  合成请求打断、音色选择 UI。
- 离线模型回复质量（离线占位回复按约定必须诚实声明离线，不做拟人伪装）。
