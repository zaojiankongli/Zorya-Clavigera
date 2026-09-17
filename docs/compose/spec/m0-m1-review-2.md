---
feature: m0-m1-review-2
status: delivered
updated: 2026-09-17
branch: master
commits: 921f2a292f019b05a33cf23e613e2d24ca747545..HEAD
---

# 二次专业审查：M0+M1（schema 归属与扩展点）

## Report

**What was built** — 对话相关 schema 从应用层 ad-hoc 创建收编为 `0004_conversation` 迁移；`ConversationStore.ensure_schema` 兼容 no-op；`ensure_vec` 按 engine 去重注册 connect 监听。

**Verification** — ruff PASS；pytest **57** PASS。

**整体判断（相对计划）**

| 维度 | 评分 | 说明 |
|---|---|---|
| M0 开发基线 | 可用 | 仍缺干净机/真 NSIS/真 Live2D |
| M1 开发基线 | 可用并收口 | 恢复/浮窗/profile 已齐；真 Key 联调待本机 |
| 架构契约 | 8/10 | 迁移权威、零 Provider、token、广播正确 |
| 可进 C0 | 是 | 应用层不再自建表；认知表应同样走 0005+ |

**Journey log**
1. 应用层 `ensure_schema` 是 C0 的定时炸弹：每个模块各建表会与迁移分叉。
2. SQLAlchemy connect 监听必须幂等注册，否则测试/重入会叠加载。

## [S1] Problem

首次审查修了工具状态与多窗口广播。二次审查发现两处会拖累 C0 的工程债：

1. **对话 schema 用 ad-hoc `ensure_schema`+ALTER**，与架构「迁移进 store、可回放」不一致，后续认知表会继续野蛮生长。
2. **`ensure_vec` 每次调用都注册 connect 监听**，重复调用会叠监听器。

## [S2] Design

- 新增迁移 `0004_conversation`（conversations / messages 扩展列 / runs.error / tool_operations / interaction_evidence）。
- `ConversationStore.ensure_schema` 变为兼容 no-op；唯一权威是 `apply_migrations`。
- `ensure_vec` 按 engine 去重注册。

## [S3] Out of Scope

Alembic 引入（当前仍用自研顺序迁移；够 M0/M1，C0 再评估）。

## Tasks

- [x] T1: 0004 迁移 — acceptance: 空库 apply 得到 0001/0002/0004
- [x] T2: ensure_vec 去重 — acceptance: 二次调用不叠监听
- [x] T3: 全量测试 — acceptance: pytest 绿
