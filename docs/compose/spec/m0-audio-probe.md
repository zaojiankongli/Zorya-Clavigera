---
feature: m0-audio-probe
status: delivered
updated: 2026-09-17
branch: m0-skeleton
commits: 86ab728c352c20538cf5d85d2cbb354c27b5990d..cea5b83a26ff80a5c0e57e6ee73d56c8abb64583
---

# M0：音频设备最小探针

## Report

**What was built** — 壳内本地 `AudioProbe`：枚举输入设备、录音（MediaRecorder）、停止、取消、回放、实时电平。可选将电平写入 `presentation.set` 的 `lip_sync` / `listen`，与表现端口联调。**不连接任何 ASR/TTS/Omni**，不写主库。

**Verification** —
- `pnpm build` PASS（含 vue-tsc）
- Core `pytest` 仍 PASS 40
- 麦克风/扬声器需在本机 `pnpm tauri dev` 手工验收（授权系统麦克风）

**手工验收**
1. `cd shell && pnpm tauri dev`
2. 允许麦克风权限
3. 选择设备 → 录音 → 停止 → 回放
4. 录音中点「取消」应丢弃片段
5. 勾选「驱动口型」时，Stub 脸应随电平开合

**Journey log**
1. 探针放在壳 WebView，M0 不把 PCM 送 Core；M3 再接 VoiceSession。
2. `createMediaElementSource` 只能对同一 audio 元素调用一次；dispose 时要停干净。

## [S1] Problem

M0 工作包要求「录音、播放、设备选择、取消最小探针，不先下载大模型」。当前壳没有麦克风/播放路径，无法提前暴露 Windows 设备与 WebView 权限问题。

## [S2] Design

### 范围

- **壳内本地探针**（WebView getUserMedia + MediaRecorder / AudioContext）
- 不连接任何 ASR/TTS/Omni Provider
- 不下载模型；不写角色主库
- 可选：播放电平驱动 `presentation.set` lip_sync（验证表现端口）

### 能力

| 功能 | 行为 |
|---|---|
| 枚举设备 | `navigator.mediaDevices.enumerateDevices` |
| 开始录音 | 选 deviceId，`getUserMedia` + `MediaRecorder` |
| 停止 | 得到 WebM/Blob，可回放 |
| 取消 | 停轨并丢弃缓冲 |
| 播放 | `Audio` / AudioContext 播放本段 |
| 电平 | AnalyserNode RMS → UI + 可选 lip_sync |

### 权限

Tauri 2 WebView 需允许麦克风。在 `tauri.conf.json` / capabilities 声明；若系统未授权，UI 显示错误而非静默失败。

### 状态机

```text
idle -> requesting -> recording -> recorded -> playing -> idle
                 \-> error
recording --cancel--> idle
recorded --cancel--> idle
```

### 与 Core

M0 不把 PCM 发给 Core。后续 M3 走 `VoiceSession` / ASR 契约；本探针只证明设备链路。

## [S3] Out of Scope

- ASR / TTS / Omni
- 全双工 VAD、回声消除
- 音频写入 LocalObjectStore（可后续）
- 多窗口唯一 audio owner 策略

## Tasks

- [x] T1: 壳 audio probe 模块与状态机 — acceptance: 可列出设备、录音、停止、取消、回放 (covers: S2)
- [x] T2: UI 面板与权限错误展示 — acceptance: 无权限/无设备时有明确错误 (covers: S2; depends: T1)
- [x] T3: 可选 lip_sync 联动 — acceptance: 播放时 stub 路口型开合 (covers: S2; depends: T1)
- [x] T4: 规格与验证记录 — acceptance: 手工验收步骤写入 Report (covers: S2; depends: T2)
