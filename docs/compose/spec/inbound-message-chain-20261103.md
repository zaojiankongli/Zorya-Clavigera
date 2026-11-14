# 入站消息链加宽 — 2026-11-03

下游早就比入口宽：`messages` 有 `modality`（text/voice/call/image）与
`media_assets`（对象仓引用），omni 与语音回合一直在写这两列。入口
`IncomingMessage` 只有一个 `text` 字段，桥接方发来的图片、语音无处表达。

## 范围

- `core/src/sora/gateway/config.py`
  - 新增 `Attachment`（`asset_id` / `object_key` / `media_type` / `alt`），
    与 `messages.media_assets` 的条目同一形状，`extra="forbid"`。
  - `IncomingMessage.attachments: list[Attachment]`，上限 `MAX_ATTACHMENTS = 4`，
    `asset_id` 不许重复。
  - `IncomingMessage.modality`：有附件为 `image`，否则 `text`。语音入站（ASR
    之后）由调用方显式传 `modality="voice"`，不在这里猜。
- `core/src/sora/gateway/service.py`：`_Job` 带 `modality` 与 `media_assets`，
  `submit` 从入站消息填，`_execute` 传给 `runs.send`；新增 `store_asset`。
- `core/src/sora/gateway/http.py`：新增 `POST /v1/assets`（原始字节上传），
  与 `/v1/messages` 共用 `_guard`（loopback、无 Origin、loopback Host、
  bearer、无 query、绑定的 account）。上限 `MAX_ASSET_BYTES = 8 MiB`；
  必填媒体类型；空体拒绝。
- `core/src/sora/app.py`：`_UtteranceAssetSink` 增 `store_attachment`
  （`purpose="inbound_attachment"`，与语音共用同一个对象仓与加密）。
- `core/src/sora/runtime/runs.py`：`send` / `_send` 增 `media_assets` 与
  `modality`（默认 `text`），写进 user 消息行并随实时事件广播。
- `tests/test_inbound_message_chain.py`（新增 12 条）：纯文本 / 带附件 /
  附件上限 / 未知字段拒绝 / 网关写入数据库 / 纯文本仍是 text / 幂等键只看文本 /
  上传成功并可读回 / 缺媒体类型 / 无对象仓 / 空体 / 上传鉴权与消息一致。

## 语义

- 附件只带**引用**：消息体是 JSON，`MAX_BODY_BYTES` 仍是 32768；字节走
  `POST /v1/assets` 单独上传（上限 8 MiB），落进对象仓后消息行只记
  `asset_id` / `object_key` / `media_type`。
- 上传与发消息共用同一道鉴权门（同一个 `_guard`）：写字节的入口不会比发
  消息更松。
- 幂等键（`digest`）仍取文本：平台重放的是同一条事件，附件不会变；若变了，
  那是新消息、新 `message_id`。
- `modality` 与 `media_assets` 在库里、实时事件里、历史读取里是同一份值
  （历史侧见 `utterance-modality-surface-20261103.md`）。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_inbound_message_chain.py`
  → 12 passed。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_inbound_message_chain.py
  ../tests/test_gateway.py` → 69 passed。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。

## 诚实清单（未做项）

- 没有病毒扫描与媒体解码：上传的字节按内容哈希存进对象仓，Core 不解码、
  不判类型是否与内容一致（`Content-Type` 由调用方声明）。
- 没有视觉模型适配器：带附件消息写入数据库后，模型看到的是文本；「看图」需要
  Vision 端口与 Provider，属于独立切片。
- **QQ 适配器的图片入站已接**（`qq-inbound-media-20261103.md`：带防护的下载口 +
  事件解析 + 接线）；语音与文件入站未做。
- 出站仍是纯文本：能力矩阵（图片/语音出站与降级链）要等第一段富媒体出站。
- 上传没有并发上限：`/v1/assets` 与消息投递不共享 admission 锁。
- 带附件的消息不参与停放（停放路径产不出看图描述，见
  `qq-inbound-media-20261103.md` 的范围一节）。
