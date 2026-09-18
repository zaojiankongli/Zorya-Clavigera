---
feature: milestone-m0-c5
status: delivered
updated: 2026-09-17
branch: master
commits: d68fd24..5b242fa
---

# 里程碑报告：M0–C5 开发机主干

## Report

**What was built** — 早空/Sora 本地伴侣开发机主干，覆盖路线图 M0、M1、C0、C2、C3、C4、C5 与 M3 语音端口骨架：

- **M0**：monorepo、协议 v1（token 不进 URL）、SQLite 迁移、Vault、对象仓、零 Provider、Tauri 壳+浮窗、Onboarding、表现端口、音频探针、sqlite-vec、冻结 exe
- **M1**：对话权威、取消/重启恢复、模型 profile、Persona、工具批准、多窗口广播
- **C0**：Evidence/Assertions/FTS、Entity、Attention、Metacognition、Embedding outbox、共同活动、关系约定、中文评测 8/8
- **C2**：Appraisal、Emotion（有原因）、Mood、Self 立场、Relationship trust/边界/修复
- **C3**：Goals、Initiative、Temporal/Ritual、Simulation
- **C4**：Inner Life、Shared Culture、World Learning、Skill Growth（已接入 IPC/对话）
- **C5**：Reflection（必带证据）、Retention、Care 非依赖、Identity 漂移检测
- **M3**：Voice 端口 + disabled 默认诚实拒绝

**Verification** —
- `cd core && uv run pytest -q`：**122 passed**
- `uv run ruff check src ../tests`：PASS
- 中文评测 `eval_c0_chinese.py`：8/8
- 迁移链 0001–0019

**路线图诚实对照**

| 验收项 | 状态 |
|---|---|
| 开发机可运行主干 | 完成 |
| 零 Provider / token / 迁移权威 | 完成 |
| 记忆/情绪/关系/目标/时间等模块 | 完成（规则/骨架级） |
| 真实云模型流式联调 | 未做（适配器有） |
| 干净 Windows / NSIS 实包 / 签名 | 未做 |
| 真 Live2D 模型 / 真 MiMo TTS 出声 | 未做 |
| 长期试用 M5 / 分发 | 未做 |

**Journey log**
1. 测试绿 ≠ 产品路径可用：C4 曾一度只在测试中，后接线进 IPC/对话。
2. 无证据不归纳、private 不外传、disabled 不假装出声——硬约束可测。
3. 下一步优先：真实模型联调、安装包、干净机，而不是再堆认知模块。

## [S1] Problem

## [S2] Design

## [S3] Out of Scope

## Tasks

- [x] T1: M0–C5 核心工作包实现
- [x] T2: 全量 pytest/ruff
- [x] T3: 里程碑报告
