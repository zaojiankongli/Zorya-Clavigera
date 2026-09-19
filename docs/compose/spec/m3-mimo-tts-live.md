---
feature: m3-mimo-tts-live
status: delivered
updated: 2026-09-19
branch: master
commits: fc1d979..HEAD
---

# M3：MiMo TTS 真实链路打通 + 中文评测

## Report

**What was built** —

- **`MiMoTTSTemplate` 从模板升级为真实适配器**（`ports/voice.py`）：
  - 端点 `https://api.xiaomimimo.com/v1/chat/completions`（OpenAI 兼容音频输出；
    经官方文档与探针确认：TTS 要求 **assistant 角色**消息携带待合成文本，
    `modalities:["text","audio"]` + `audio:{voice,format}`，音频 base64 于
    `choices[0].message.audio.data`）
  - 可配置：`SORA_MIMO_BASE_URL / SORA_MIMO_TTS_MODEL / SORA_MIMO_TTS_VOICE /
    SORA_MIMO_TTS_FORMAT`；错误分层（网关 4xx 带原文 / 连接失败），不无限重试
  - 测试钩子（MockTransport）+ 空文本拒绝
- **中文评测脚本**（`core/scripts/mimo_tts_eval.py`）：M3 要求的五类固定用例
  （短句/长句/数字/人名/停顿），WAV 头探测真实采样率，逐例存盘 WAV 供真人试听
- Key 只走 `SORA_MIMO_API_KEY` 环境变量；仓库与报告零泄漏

**实测记录（冰糖音色，PCM16 单声道，采样率 24000Hz 由 WAV 头证实）** —

| 用例 | 字数 | 延迟 | 音频时长 | PCM |
|---|---:|---:|---:|---:|
| 短句 | 4 | 1125ms | 0.80s | 38,400B |
| 长句 | 41 | 3687ms | 7.52s | 360,960B |
| 数字 | 35 | 2219ms | 4.96s | 238,080B |
| 人名 | 14 | 1812ms | 2.88s | 138,240B |
| 停顿 | 22 | 2030ms | 4.80s | 230,400B |

MIMO_TTS_EVAL_OK（5/5）；WAV 试听文件在 `dist/mimo-tts-eval/`（gitignore，
主观音色/自然度评价留给用户）。

**关键发现（诚实记录）** —

1. **MiMo TTS 无流式接口**：`chat/completions` 整段返回（社区项目与实测一致）。
   首音延迟=整段合成延迟：短句 1.1s、长句 3.7s——**分句队列是延迟必需**，
   按句切分可把首音压到 ~1.1s（M3 的"分句流式 TTS"落在语句队列层，适配器已支持逐句调用）
2. TTS 走 assistant 角色消息的"让模型念这句话"语义——与产品约束
   （播报文本必须与角色回复一致）天然契合，不存在让语音服务改写文本的通道
3. 限时免费状态未在本次验证（计费说明见官方文档），不宣称永久免费

**Verification** —

- `uv run ruff check src ../tests scripts`：PASS；`uv run pytest -q`：**164 passed**（+4）
- 评测脚本实跑 MIMO_TTS_EVAL_OK（上表）；适配器单测 4 项（成功/401/空文本/无音频）
- 运行时接线不变：`SORA_VOICE_PROFILE=mimo-tts-template` + Key 即在 Core 内生效

## [S1] Problem

M3 的 MiMo TTS 适配器只是抛错的模板，语音链路从未真正联网。

## [S2] Design

- 探针驱动开发：先最小请求确认请求/响应契约（assistant 角色、base64 音频），
  再落适配器，最后补离线单测——契约错误在探针层消化，不进实现
- 评测只做机器可验证的部分（结构/时长/延迟），音色主观质量交给用户听 WAV

## [S3] Out of Scope

打断清空/播放队列（壳音频层）、ASR、声纹复刻（voicedesign）、长文本成本压测。

## Tasks

- [x] T1: 真实适配器 + 配置面
- [x] T2: 评测脚本五类用例 + WAV 试听
- [x] T3: 4 项单测 + 全量绿
- [x] T4: 切片报告（脱敏）
