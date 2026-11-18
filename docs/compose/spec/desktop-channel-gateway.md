---
feature: desktop-channel-gateway
status: implemented-verified
updated: 2026-10-16
---

# Desktop Channel Gateway (Core)

> **2026-11-17 更新**：原生平台适配器现为 **SnowLuma / OneBot v11**（反向 WebSocket，
> 见 `onebot-snowluma-channel-20261107.md`）。此前记录的
> **QQ 官方机器人适配器已于同日整体移除**（源码 `旧官方适配器` / `旧协议编解码` 已删除，项目
> 只维持 SnowLuma 一条 QQ 通路）。本文其余契约（loopback HTTP 入口、四字段信封、幂等、202
> 重发、路由与记忆语义）**全部不变**；`native_adapters` 现在按实际启用情况返回（零配置时仍为空）。
> 下面 §「Platform Adapter Choices」记录**已选与未选**。

## Delivered Boundary

An opt-in local HTTP server accepts messages from separately operated QQ, WeChat,
or custom bridges. It shares the desktop Core's RunController, ConversationStore,
cognition, persona, relationship and tool approval policy. The HTTP endpoint
itself does not log into platforms, register platform callbacks, or send any
external messages: the bridge initiates each request and receives a final text
reply for that request, or a bounded pending/terminal response.

**A native platform adapter is a separate, opt-in layer on top of this endpoint**
(`sora/gateway/adapters/`, first one: QQ official bot, 2026-10-16). It is outbound
(connects to the platform, receives pushed events, sends replies by REST) and so
does **not** go through the loopback listener; it drives the *same*
`LocalChannelGateway` in-process so claims, idempotency, admission limits, reply
holds and route/memory semantics are identical. Zero credentials keep it
disabled: no outbound connection, and `native_adapters` stays empty.

The listener is fixed to IPv4 `127.0.0.1`, separate from desktop IPC. There is no
host setting, outbound connector, CORS support, bridge WebSocket, or Core admin
command dispatcher on this server. Uvicorn proxy headers and HTTP access logging
are disabled. Requests from non-loopback peers, browser Origin headers, and Host
values other than `127.0.0.1`/`localhost` are rejected. No token belongs in a URL.
Only the desktop authenticated WS exposes gateway configuration status.

Zero configuration opens no gateway socket and creates no gateway tables. Invalid
enabled configuration fails closed and leaves desktop IPC available. Configuring
the gateway does not configure a model or voice provider. Messages use the
existing selected Core model; its existing offline fallback remains in force.

## Configuration

Configuration is read once during Core startup. Restart Core to change it. No
credentials or gateway enablement were installed as part of this implementation.

| Variable | Contract |
| --- | --- |
| `SORA_GATEWAY_ENABLED` | Absent or `0`: disabled. Exactly `1`: request enablement. Other values: misconfigured. |
| `SORA_GATEWAY_TOKEN` | Required when enabled. Independent random bearer secret, 32-256 characters from `[A-Za-z0-9._~+/=-]`. Must differ from the desktop shell session token. Not returned in status or written to gateway logs. |
| `SORA_GATEWAY_ALLOWLIST` | Required JSON array, 1-64 exact `{channel, account_id, sender_id}` bindings. No wildcards, duplicate entries or additional fields. |
| `SORA_GATEWAY_PORT` | Integer `0-65535`, default `18791`. `0` chooses a free port; desktop `gateway.status` reports the address. Port conflict reports unavailable, without switching to a public listener. |
| `SORA_GATEWAY_TIMEOUT_S` | Integer `1-120`, default `60`. Deadline covers dispatch and generation; cancellation/SQLite cleanup can take additional time. |

Example allowlist shape (illustrative IDs only):

```json
[
  {"channel":"qq","account_id":"qq-bot-account","sender_id":"owner-qq-id"},
  {"channel":"wechat","account_id":"wecom-application","sender_id":"owner-wecom-id"}
]
```

`account_id` identifies the receiving bot/application/account configured by the
bridge, not the sender. The bridge supplies it in `X-Sora-Account-ID`; it is checked
together with the envelope channel and sender. One gateway bearer token grants
access to the configured bindings, not separate mutually untrusted tenants.
The token holder is a trusted local bridge and must validate the platform's real
event identity. These headers cannot prove identity against the platform itself.

This is one user's companion. All allowlisted sender IDs must represent that same
owner across platforms; their long-term memory/persona/relationship are shared.
Conversation history is separated by route, but cognition is intentionally shared.
Allowlisting arbitrary contacts would contaminate that identity. Group delivery
and other recipients require a future explicit audience/privacy policy. A bridge
should accept private owner messages and return replies only to that same origin.

## Bridge HTTP Contract

`POST http://127.0.0.1:<port>/v1/messages`

Required headers: `Authorization: Bearer <gateway-token>`,
`X-Sora-Account-ID: <configured-account-id>`, `Content-Type: application/json`.
Query strings, compressed bodies and extra envelope fields are rejected.

```json
{
  "channel": "qq",
  "sender_id": "owner-qq-id",
  "conversation_key": "private-owner-thread",
  "message_id": "platform-stable-message-id",
  "text": "Hello"
}
```

Channels: `qq`, `wechat`, `custom`. Identifiers are nonempty strings up to 128
characters, without control characters or surrounding whitespace. Text is 1-4096
Unicode characters, nonblank, without NUL or invalid surrogate encodings. The raw
body limit is 32768 bytes, including chunked bodies, with a five-second read
deadline. Final reply text is limited to 16384 characters; oversized replies fail
with `reply_too_large` and are not silently truncated.

An optional `attachments` array carries up to 4 references to bytes already in
the object store (see `POST /v1/assets`). Each entry is
`{"asset_id", "object_key", "media_type", "alt"}`; `alt` is optional and bounded
to 200 characters. A message with attachments records `modality="image"` and the
references on the user row. Unknown fields anywhere in the envelope or an entry
are rejected (`invalid_envelope`, 422).

`POST http://127.0.0.1:<port>/v1/assets`

Same authentication headers as `/v1/messages`, but the body is the raw bytes and
`Content-Type` is the media type (a JSON content type is refused with
`media_type_required`, 415). The ceiling is 8 MiB (`asset_too_large`, 413); an
empty body is `asset_empty` (400). Response `201`,
`Cache-Control: no-store`:

```json
{
  "asset": {
    "asset_id": "…",
    "object_key": "sha256e:…",
    "media_type": "image/png"
  }
}
```

The bytes are stored through the same object store and encryption as every
other asset. The bridge is expected to upload first, then send the message that
references the returned `asset_id` / `object_key`. If no object store is
available the endpoint answers `asset_storage_unavailable` (503) rather than
pretending the upload succeeded.

Successful final response (`200`, `Cache-Control: no-store`):

```json
{
  "channel": "qq",
  "sender_id": "owner-qq-id",
  "conversation_key": "private-owner-thread",
  "message_id": "platform-stable-message-id",
  "status": "completed",
  "duplicate": false,
  "reply_text": "The first message\nThe second\nThe third",
  "reply_bubbles": ["The first message", "The second", "The third"]
}
```

A completed turn also carries `reply_bubbles`: the assistant messages of that
run **in the order they were said** — one entry per bubble, newline-joined
into `reply_text` as well. A bridge that speaks one platform message per entry
sends them as several messages; a bridge that keeps one long message can send
`reply_text` unchanged and lose nothing but the separation. The QQ adapters send
each bubble as its own platform message with a short beat between neighbours,
capped by the platform's passive-reply allowance per original message (4 private /
5 group); bubbles beyond it are dropped, counted, and signalled on the last sent
piece exactly as over-long single replies are today.

The response includes only route identifiers, status, duplicate flag, optional
fixed error code, and final reply text. It never contains Core conversation/run
IDs, a history snapshot, stream deltas, private inner state, tool proposals,
approval controls, URL events, provider configuration or raw exceptions.

The HTTP request waits at most 30 seconds (or the configured run timeout plus one
second if smaller). A longer run returns `202`, `Retry-After: 1`, and status
`pending`, `running`, or `cancelling`, with no `reply_text`. Re-submit the identical
message to wait again. HTTP disconnection does not cancel an accepted job. Do not
generate a new message ID merely because a response was lost.

`POST /v1/messages/cancel` uses the same authentication and four identity fields
(`channel`, `sender_id`, `conversation_key`, `message_id`), without `text`. It can
only cancel that exact allowlisted request. It cannot accept an arbitrary Core
run ID. Cancellation after completion returns the completed result. Cancellation
does not undo already recorded user turns, memories or previously approved tools.

| HTTP | Result and retry behavior |
| --- | --- |
| `200` | `completed`; only here is `reply_text` present. A duplicate returns the same persisted assistant message when still available. |
| `202` | `pending`, `running`, `cancelling`; wait at least one second and repeat the same request. |
| `409` | `cancelled` or `interrupted` are terminal for that message ID. `idempotency_conflict` rejects different text with the same identity. |
| `429` | `gateway_busy`; unaccepted, retry after at least one second. |
| `504` | `timed_out`; the known Core run was stopped. Terminal; same ID does not regenerate. |
| `502` | `failed`, with `run_failed` or `reply_too_large`. Terminal; same ID does not regenerate. |
| `410` | `unavailable` / `reply_unavailable`; the original message is absent or behind a memory revision boundary. No stale cached text is returned. |
| `400/401/403/404/408/413/415/422/500/503` | Sanitized rejection such as invalid JSON, unauthorized token, unallowed binding, unknown cancellation target, body timeout/size, invalid envelope, internal error or unavailable service. Storage failures can occur after a durable claim; retry the same ID to learn its state. |

A second message submitted while its route's previous turn is still running is **accepted and kept**, not refused: the gateway writes it as `deferred`, answers `202` with status `pending`, and dispatches it itself once the first turn settles. Arrival order within a route holds — a burst sent during one turn answers one turn at a time, oldest first. Re-submitting a request already stored as `deferred` re-dispatches it right away when its route is free, so a parked request recovers across a gateway restart without waiting for a platform re-push. A `deferred` claim that carries a user message id belongs to the Core reply-hold queue instead (its schedule gate applies); the gateway never re-dispatches those — they deliver through the Core turn machinery.

Rejected requests use `{"status":"rejected","error":{"code":"..."}}`.
No validation input echo or provider/SQL exception is included. The existing
OpenAI-compatible model sometimes emits transport failures as ordinary text;
the gateway also recognizes that adapter's two diagnostic prefixes and returns
`run_failed` instead of forwarding their body/exception. This is a compatibility
guard, not a general model-output secret classifier.

## Persistence, Routing And Desktop Integration

GatewayStore.ensure_schema owns only `gateway_routes` and `gateway_requests` plus
the route index in the existing SQLite fact database. No shared migration or
schema file changes are required. These tables travel with ordinary DB backups.
An immutable SHA-256 route key covers the structured tuple
`(channel, account_id, sender_id, conversation_key)`; the request primary key adds
`message_id`. Request text is hashed to detect collisions with different payloads.
The gateway stores neither a second copy of request text nor cached reply text.

Conversation creation and its gateway mapping commit together. Each route retains
one Core conversation ID across messages and restarts. It never adopts whichever
desktop conversation happens to be latest. Replies are selected by the persisted
conversation, run and assistant-message IDs, complete statuses, assistant role,
and current memory revision. A forget operation can therefore invalidate replay.

Implicit desktop `core.snapshot` excludes gateway conversations both from default
selection and its conversation list, including after the gateway is disabled.
Explicit desktop conversation selection remains supported. Desktop main/floating
views still share their selected Core conversation, as described in
`docs/spec/conversation-context-v1.md` section 14. External routing adds bounded
histories without creating another persona or cognition owner.

At most eight accepted jobs execute concurrently, one per route. A second distinct
message on a busy route is rejected rather than cancelling the first. The HTTP
server limits concurrent connections/tasks to 32. Completed dedupe records are
retained for the life of the local DB; no age eviction silently permits replay.
Storage grows with accepted messages just like existing Core conversation history.

Claims commit before dispatch, providing at-most-once dispatch attempts, not a
distributed exactly-once guarantee. A crash may happen after Core has saved a user
turn but before its run IDs are attached. Startup reconciles known completed runs;
all other outstanding claims become `interrupted` without automatic regeneration.
If dispatch itself times out before IDs are returned, it is stopped and reported
`interrupted`; a partial Core turn may exist until normal restart recovery. The
gateway never guesses a latest run to cancel or return. A deliberate new attempt
needs a new platform message ID and may repeat prior semantic effects.

RunController continues to broadcast events only through CoreContext's existing
authenticated desktop emitters. Tool approval and `shell.open_url` stay on that
desktop channel. HTTP bridges neither subscribe to those events nor approve tools.
Global single-user memory/relationship notifications remain desktop-visible;
desktop views should filter conversation events by their selected conversation ID.
No outbound delivery receipt is implied by returning text to a bridge.

## Desktop Status Contract

After first-message WS authentication with the shell session token, send a standard
Envelope of type `gateway.status` and empty payload. The reply has type
`gateway.state`, the request ID as `reply_to`, and this payload:

```ts
{
  enabled: boolean;
  state: "disabled" | "misconfigured" | "starting" | "listening"
       | "unavailable" | "stopping" | "stopped";
  platforms: Array<"qq" | "wechat" | "custom">;
  binding_count: number;
  endpoint: string | null;
  inflight: number;
  max_inflight: number;       // 8
  max_text_chars: number;    // 4096
  timeout_s: number;         // default 60
  error: string | null;
  native_adapters: string[]; // enabled adapter names; [] when unconfigured
  adapters?: Record<string, unknown>; // per-adapter state: no secrets, no openids
}
```

`enabled` reports requested enablement, not successful listening. Readiness requires
`state === "listening"`. `platforms` is the sorted configured set, not an online
platform connection list. Status does not expose credentials or binding IDs.
Error codes: `invalid_enabled`, `invalid_token`, `shared_shell_token`,
`invalid_allowlist`, `invalid_limits`, `core_unavailable`, `storage_unavailable`,
`bind_failed`, `listener_failed`. No new protocol type class/schema is introduced.

## Platform Adapter Choices

平台适配器分**已选**与**未选**两类，避免把「接口存在」读成「平台已接通」。

**已选（2026-11-07，2026-11-17 收敛为唯一 QQ 通路）**：**SnowLuma / OneBot v11**——QQ 协议
实现交给 SnowLuma，Core 只在网关上监听 `/onebot/ws`，由 SnowLuma 的 wsClient 主动连入；
鉴权沿用 OneBot 标准的 `Authorization: Bearer <token>` 头。契约与验收见
`onebot-snowluma-channel-20261107.md`。QQ 官方机器人适配器（`旧官方适配器` / `旧协议编解码`）
已于 2026-11-17 整体移除：项目只维持 SnowLuma 一条 QQ 通路，不再复制第二套 QQ 协议。

**未选**：WeChat 公众平台 / 企业微信应用 / 个人微信会话（三者是不同产品与授权模型；
个人微信无官方 API，hook 方案有封号风险，用户已决定搁置）、custom。
受支持的访问方式与已鉴权的事件契约，并单独授权对外发送。

## Verification

日期：2026-09-19；环境：当前 Windows 开发机、Python 3.12 项目环境、隔离临时 SQLite。

| 检查 | 命令 / 场景 | 结果与范围 |
|---|---|---|
| Gateway 契约测试 | `cd core; uv run pytest -c pyproject.toml -q ../tests/test_gateway.py` | **30 passed**：零配置不开 socket/schema、鉴权与 allowlist 拒绝、envelope 校验、幂等/去重、pending/202/重试、取消、超时、并发上限、回复过大、记忆 revision 边界、状态上报 |
| Core 全量 | `uv run pytest -q` | **458 passed**（与 C2 统一认知提交同轮全量）；GatewayStore 路由/请求表随备份迁移，非共享迁移 |
| Core lint | `uv run ruff check src ../tests` | 通过 |
| 启动/鉴权烟测 | `uv run python scripts/acceptance_smoke.py` | 通过；六类 Provider disabled，gateway 零配置不开端口 |

Tests use temporary SQLite databases and loopback HTTP only; fake model streams
exercise final replies, failures and tool approval without platform credentials
or outbound messages. Real QQ/WeChat delivery, real model/voice providers,
clean-machine packaging and signing have not been tested. This is Core endpoint
implementation, not full desktop or platform application acceptance. Configuration
was read from the documented env vars in tests; no credentials or gateway
enablement were installed by this implementation.
