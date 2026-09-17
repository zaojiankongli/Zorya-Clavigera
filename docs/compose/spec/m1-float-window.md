---
feature: m1-float-window
status: delivered
updated: 2026-09-17
branch: m1-float
commits: b112a7d0bc9ff1d9bec64943e394f8fd57484ccc..8d5fa6b0c5d9b1ef1b9298931102aa5e2b2aaf86
---

# M1 收尾：浮窗 + 模型联调入口

## Report

**What was built** —
- Tauri 浮窗 `float`（无边框/置顶/默认隐藏）+ `float.html` / `FloatApp.vue`
- 浮窗连同一 Core：首条 auth、`core.snapshot` + `presentation.get`、流式 delta 增量
- 托盘「显示浮窗」；主窗 toggle；浮窗回主窗
- 主窗列出 `model.profiles`（available/active）与联调环境变量说明
- Vite 多页构建（index + float）

**Verification** — `pnpm build` PASS（含 float.html）；`cargo test --lib` 2 passed；`cargo check` PASS。浮窗需本机 `pnpm tauri dev` 手工看置顶/透明。

**Journey log**
1. 浮窗必须独立入口页，否则 Vite 只会打 index。
2. 一致性靠 Core 广播 + snapshot，不是两个前端各存状态。

## [S1] Problem

M1 验收要求主窗/浮窗状态一致；此前只有 `core.snapshot` 与广播，没有浮窗 UI。真实模型 profile 也缺少主窗可见入口。

## [S2] Design

### 浮窗

- Tauri 第二窗口 `float`：无边框、置顶、透明、默认隐藏
- `float.html` + `FloatApp.vue`：连同一 Core WS（首条 auth）、拉 `core.snapshot` / `presentation.get`，显示 Avatar + 最近消息
- 流式 delta 增量更新 lastAssistant
- 托盘「显示浮窗」；主窗按钮 toggle；浮窗「主窗」`show_main_window`

### 模型联调入口

- 主窗展示 `model.profiles`（available / active）
- 文档化 `SORA_OPENAI_API_KEY` + `SORA_MODEL_PROFILE=openai-compatible-default`

## [S3] Out of Scope

- 透明点击穿透/命中测试（后续 M3）
- 多浮窗

## Tasks

- [x] T1: 浮窗窗口与 UI — acceptance: 托盘/主窗可开关浮窗，显示与主窗同源状态
- [x] T2: 模型 profile 展示 — acceptance: 主窗列出 profiles
- [x] T3: 构建验证 — acceptance: cargo test/check + pnpm build
