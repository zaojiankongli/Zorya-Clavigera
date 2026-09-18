---
feature: m3-voice-ports
status: delivered
updated: 2026-09-17
branch: m3-voice
commits: 27c25a227cde8d66ff0d51ac8335e035ca923ff6..HEAD
---

# M3：语音端口深化 + 验收记录

## Report

**What was built** —
- `ports/voice.py`：Synthesizer/Recognizer/Session 协议；Disabled 默认；MiMo 模板无 Key 不连网
- `voice.profiles` / `voice.speak`：disabled 时明确拒绝，**不假装出声**
- profiles available 与环境 Key 联动

**Verification** — ruff PASS；pytest **122** PASS。

**本机验收（需人工）** — 配置 `SORA_MIMO_API_KEY` 后完成 capability probe 再启用 TTS；keyring 存储；打断清空播放队列属壳侧，已有取消协议基础。

## [S1] Problem

M3 要求 TTS/ASR/VoiceSession 契约、打断清空、零 Provider 默认。已有壳侧录音探针，Core 侧语音端口与健康状态仍薄。

## [S2] Design

### Core 语音端口

- `ports/voice.py`：`SpeechSynthesizer` / `SpeechRecognizer` / `VoiceSession` Protocol
- 实现：`DisabledSynthesizer` / `DisabledRecognizer`（默认）、`MiMoTTSTemplate`（仅配置模板，无 Key 不连网）
- `voice_profiles` 列表：disabled / mimo-tts-template / custom

### 行为

- 无 Key：health.voice 全 disabled
- `voice.speak` 命令：disabled 时返回明确错误，不假装出声
- presentation.lip_sync 仍由壳音频电平驱动（已有）

### 验收记录

文档化：打断语义、双播禁止、keyring 依赖——代码骨架 + 本机探针步骤。

## [S3] Out of Scope

真实 MiMo 调用、Pipecat、全双工 VAD。

## Tasks

- [x] T1: voice ports + profiles
- [x] T2: IPC voice.speak / voice.profiles
- [x] T3: 测试与 Report
