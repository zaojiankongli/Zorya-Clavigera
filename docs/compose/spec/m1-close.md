---
feature: m1-close
status: delivered
updated: 2026-09-17
branch: m1-close
commits: a4f633e0f6087f02eb11d54b86971b7acfcec61e..e37ce940be60425137dd5c1956be017ed39543e8
---

# M1 收尾：重启恢复与验收清单

## Report

**What was built** — 启动时 `recover_incomplete_after_restart()`：半截消息→cancelled、未完成 run→cancelled、proposed/running 工具→unknown；完成态不动。Health 增加 `model_profile`（默认 offline-v1）。启动日志记录恢复计数。

**Verification** —
- `uv run ruff check` PASS
- `uv run pytest -q` PASS **57**
- `acceptance_smoke.py` PASS（health 含 model_profile=offline-v1）

**M1 验收对照（收口）**

| 路线图验收 | 结论 |
|---|---|
| 主窗/浮窗状态一致 | 代码：broadcast + snapshot + float UI（本机点验浮窗） |
| 取消后不继续输出旧回合 | 通过（pytest cancel） |
| 重复确认不重复领取 | 通过（idempotency_key） |
| 中断后不假报工具成功 | 通过（proposed→unknown / reject） |
| 恢复不依赖 provider 会话 | 通过（SQLite + recover） |
| 模型网关不支持时明确降级 | 通过（offline / 网关错误文案） |
| 真实模型流式联调 | **适配器有；本机未用真 Key 验收** |

**Journey log**
1. 重启恢复只承诺「已知边界」：不自动续跑、不假装 complete。
2. 工具 unknown 必须人工/协议再确认，避免崩溃后静默成功。

## [S1] Problem

M1 验收要求「重启后恢复消息与应用状态，不依赖 provider 会话；批准后的恢复只承诺已知边界」。此前缺启动时对半截 run / 待批准工具的收敛，health 也未暴露当前模型 profile。

## [S2] Design

### 启动恢复（已知边界）

`ConversationStore.recover_incomplete_after_restart()`：

| 前状态 | 恢复后 |
|---|---|
| message `streaming` | `cancelled`（保留半截正文） |
| run `pending`/`streaming` | `cancelled` + `interrupted by restart` |
| tool `proposed`/`running` | `unknown`（须重新确认/核对） |
| tool terminal / message complete | 不动 |

不自动续跑模型；不把半截标成 complete。

### Health

增加 `model_profile` 字段（`SORA_MODEL_PROFILE` / 默认 offline-v1）。

### M1 验收清单（收口）

见 Report Verification。

## [S3] Out of Scope

- C1 记忆模块
- 生产级云模型费用/限流

## Tasks

- [x] T1: recover_incomplete_after_restart — acceptance: 半截与 proposed 被收敛；complete 不动 (covers: S2)
- [x] T2: health.model_profile — acceptance: 默认 offline-v1 (covers: S2)
- [x] T3: 测试全绿 — acceptance: pytest (covers: S2)
