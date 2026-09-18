---
feature: m0-c4-professional-review
status: delivered
updated: 2026-09-17
branch: master
commits: 2ced1b3..HEAD
---

# 专业审查：M0–C4 主干

## Report

**What was built** — 审查发现最严重问题是 **C2–C4 模块只在测试中存在**，未接入运行中的 Core（app/IPC/对话），违背路线图「经历能改变以后行为」。本片完成：

1. `app.py` 实例化 culture / inner / world / skills / simulation / temporal
2. `CoreContext` 挂载全部应用服务
3. WS 协议：culture.* / inner.* / world.* / skill.* / sim.* / temporal.*
4. 对话挂钩：梗 cue → culture；兴趣 → world；private cue → inner（不进用户事实）
5. 集成测试 `test_integration_c4.py`

**Verification** — ruff PASS；pytest **113** PASS。

**对计划的整体判断**

| 维度 | 结论 |
|---|---|
| 模块覆盖面 M0–C4 | 工作包核心均有实现 |
| 应用集成 | 本轮修复前不合格；修复后主路径可用 |
| 契约 | 零 Provider、token、迁移权威、无因情绪、私密 inner 保持 |
| 真实模型/干净机/NSIS 实包 | 仍未做（与路线图验收一致） |

**Journey log**
1. 不能把「有测试」等同于「产品路径可用」；每个能力必须进 IPC/运行时。
2. 知识/文化/内在层进对话时必须默认隔离（private / 不当事实）。

## [S1] Problem

M0–C4 代码量大，但集成度不足。

## [S2] Design

统一挂载 + 协议 + 对话钩子，不改领域语义。

## [S3] Out of Scope

M3 完整语音、M5 分发、C5。

## Tasks

- [x] T1: 接线 app/IPC/runs
- [x] T2: 协议命令
- [x] T3: 集成测试
