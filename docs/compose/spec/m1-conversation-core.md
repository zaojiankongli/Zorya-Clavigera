---
feature: m1-conversation-core
status: delivered
updated: 2026-09-17
branch: m1-conversation
commits: fe65574f2b98e60ce53aec06af092b1feb42c710..137c90a41ccc52532e2f7e7009db48bdb561e893
---

# M1 第一片：持续对话核心（消息 / run / 可取消）

## Report

**What was built** — 应用内对话权威：`conversations` / 扩展 `messages`/`runs` / `tool_operations`；`OfflineModel` 确定性流式（零网络）；`RunController` 支持取消（半截消息标 `cancelled`，不伪造成 complete）；WS `conversation.send|cancel|history` 与 `delta/message/run_state` 事件；主窗聊天 UI；`tool.save_note` 幂等。

**Verification** —
- `uv run ruff check` PASS
- `uv run pytest -q` PASS **45**（含 send/cancel/history/idempotent note）
- `pnpm build` PASS

**Journey log**
1. 取消必须走 run/message 状态机，不能只 `task.cancel()` 丢事件。
2. 同一 conversation 单 active run；新 send 会 cancel 旧 run。
3. 真实云模型 profile 与批准恢复属后续片；本片默认 offline-v1。

## [S1] Problem

M0 只有 health/onboarding/表现探针，没有「同一个角色」的对话权威：消息、run、取消、历史恢复。M1 要求这些状态在应用内可持久、可恢复，且不依赖 provider 会话。

## [S2] Design

### 存储（迁移 0004）

| 表 | 用途 |
|---|---|
| `conversations` | 会话 id、标题、创建/更新时间、state_revision |
| `messages` | 已有表扩展：conversation_id、role、content、run_id、seq、status |
| `runs` | 已有表扩展：conversation_id、status、provider_profile、started/ended、error |
| `tool_operations` | operation_id、run_id、name、args_hash、state、idempotency_key |

`messages.status`: `streaming | complete | cancelled | error`  
取消后的 run：`cancelled`；已完成 token **不得**在取消后继续追加。

### 模型端口

```text
ConversationModel
  stream(conversation_ctx, user_text) -> AsyncIterator[ModelEvent]
  cancel(run_id)
```

- `OfflineModel`（默认）：确定性回显/模板，零网络，保证 M1 可测  
- `PydanticAIModel`：有 profile 时接线；本片用 `TestModel` 路径验证工具循环骨架  
- 无 Key：UI 显示「离线模式」，不假装已连云

### 协议

| type | 说明 |
|---|---|
| `conversation.send` | `{conversation_id?, text}` → 启动 run |
| `conversation.cancel` | `{run_id}` |
| `conversation.history` | `{conversation_id, limit?}` |
| `conversation.delta` | 事件：`{run_id, conversation_id, seq, text, done}` |
| `conversation.message` | 事件：整条完成消息 |
| `conversation.run_state` | 事件：run status |

鉴权后才能发业务命令（沿用 M0）。

### 运行时

- 每个用户回合一个 `run_id`；同一 conversation 同时只允许一个 active run（新 send 取消旧 run 或拒绝）
- 取消：停止流式、将未完成消息标 `cancelled`，run=`cancelled`
- 恢复：重启后从 SQLite 读历史；不恢复未完成流式中的半截 token 为 complete
- 工具（最小）：`save_note`（写入 data/notes/）带 idempotency_key，重复确认不二次写

### UI

主窗聊天：历史列表、输入框、发送/取消、离线/错误横幅。无浮窗（M1 后续片）。

### Persona 装配（最小）

系统提示：稳定身份短文 + 当前零 Provider 说明 + 用户称呼（若有）。不编造共同经历。

## [S3] Out of Scope

- 真实云模型联调与流式质量（单独 profile 片）
- Shared Episode 认定
- 浮窗、工具批准 UI 全量
- Memory/Emotion 模块

## Tasks

- [x] T1: 迁移 + ConversationStore — acceptance: 消息/run 可写读，历史按会话 (covers: S2)
- [x] T2: OfflineModel + RunController 取消 — acceptance: 取消后无后续 delta，消息 status=cancelled (covers: S2; depends: T1)
- [x] T3: WS 协议与 chat UI — acceptance: 主窗可发送、看到流式、取消、重启后历史仍在 (covers: S2; depends: T2)
- [x] T4: 工具 idempotency 最小 — acceptance: 同 operation 重复提交不重复副作用 (covers: S2; depends: T2)
- [x] T5: 测试与 Report — acceptance: pytest 覆盖取消/历史/幂等 (covers: S2; depends: T3)
