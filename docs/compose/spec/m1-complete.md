---
feature: m1-complete
status: delivered
updated: 2026-09-17
branch: m1-conversation
commits: a4bdde5372f955f7875a522cf0440d83073ccd25..7fc68d68a48305cade290e3d83a1686b805971e8
---

# M1：持续对话核心（完成包）

## Report

**What was built** —
- **模型 profile**：`offline-v1`（默认）、`pydantic-ai-test`、`openai-compatible-default`（无 Key 回退 offline；网关错误明确降级）
- **Persona v2 装配**：身份 / 约定 / 当前状态 / 记忆槽 / 称呼 → 系统提示
- **工具运行时**：`notify` 自动；`open_link` / `save_note` 需批准；幂等键；TTL；超时
- **交互证据** `interaction_evidence`（非 Shared Episode）
- **`core.snapshot`**：消息 + presentation + onboarding，供多窗口对齐
- 协议：`tool.propose/approve/reject/manifest`、`model.profiles`、`core.snapshot`

**Verification** —
- `uv run ruff check` PASS
- `uv run pytest -q` PASS **52**
- `pnpm build` PASS
- 本机未配置云 Key：openai 路径以「无 Key 回退」验收；有 Key 时设 `SORA_OPENAI_API_KEY` + `SORA_MODEL_PROFILE=openai-compatible-default`

**Journey log**
1. 工具批准必须与 idempotency_key 绑定，否则重复确认会二次副作用。
2. 模型网关失败必须用户可见，不能静默无限重试。
3. 浮窗本片用 `core.snapshot` 对齐；独立浮窗壳留给后续。

## [S1] Problem

M1 要求「不同窗口、重启和工具中断仍面对同一个角色」。仅有离线对话第一片不够，还需模型 profile、Persona 装配、工具批准/超时、交互证据、快照一致性。

## [S2] Design

### 模型 profile

| id | 说明 |
|---|---|
| `offline-v1` | 默认，零网络 |
| `pydantic-ai-test` | 本地 TestModel 联调工具环 |
| `openai-compatible-default` | 需 `SORA_OPENAI_API_KEY`（或 OPENAI_API_KEY）；无 Key 自动回退 offline |

网关错误/断网：明确降级文案，不无限重试。

### Persona v2 装配

`persona.assembly.PersonaSlots`：identity / agreements / current_state / memory_slots / nickname。系统提示由 slots 生成；不宣布 Shared Episode。

### 工具

- `notify`：自动，写 `data/notifications.log`
- `open_link`：需批准；仅 http(s)；事件 `shell.open_url`
- `save_note`：需批准；幂等键；`data/notes/`
- 状态：`proposed → running → succeeded/failed/cancelled`
- 重复 idempotency_key 不二次副作用
- 批准 TTL；执行超时

### 一致性

`core.snapshot` 返回 conversation + messages + presentation + onboarding，供任意窗口对齐。

### 证据

`interaction_evidence`：user_turn / assistant_turn，schema-compatible，非 Shared Episode。

### 无 Key / 离线

`model.profiles` 报告 available；UI 离线文案已有。

## [S3] Out of Scope

- 真实云模型生产评测与费用
- 浮窗独立进程（同一 Core 快照已提供）
- Memory C1 模块

## Tasks

- [x] T1: profile 与 OpenAI 兼容适配器 — acceptance: 无 Key 用 offline；有 Key 可流式（本机有 Key 才测） (covers: S2)
- [x] T2: Persona 装配 — acceptance: 系统提示含身份/约定/称呼 (covers: S2)
- [x] T3: 工具批准/拒绝/超时/幂等 — acceptance: pytest (covers: S2)
- [x] T4: 证据表 + snapshot 命令 — acceptance: send 后 evidence≥1；snapshot 含消息 (covers: S2)
- [x] T5: 全量测试 — acceptance: pytest 全绿 (covers: S2)
