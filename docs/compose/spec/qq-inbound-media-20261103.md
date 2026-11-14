# QQ 图片入站：取字节的那道门与接线 — 2026-11-03

入站消息链、对象仓、看图端口都已就位，但**真实用户路径**（QQ 群里 @ 她说
一句话，或者直接发一张图）走不通：适配器只发文本，事件里的 `attachments`
被整段忽略，只有图片没有配文的消息甚至被判成脏数据丢掉。

这一片接上它，重点在**取字节这一步的安全**：图片地址由事件给出，也就是由
对端控制，直接去取就是一个服务端请求伪造入口。

## 范围

- `core/src/sora/gateway/adapters/media_fetch.py`（新增）
  - `AttachmentFetcher.fetch(url)`：只允许 `https`；主机名解析出的**每一个**
    地址都必须全局可路由（回环、私有、链路本地、保留、组播、未指定一律拒绝）；
    连接固定在已校验的地址上（DNS 重绑定窗口已关，见
    `media-fetch-pinned-dns-20261109.md`）；体量上限 8 MiB，读取期限 15 s；
    `content-length` 与实际流式长度两道都查。
  - `MediaFetchError.code` 是闭词汇（`https_required` / `host_not_global` /
    `invalid_url` / `http_error` / `too_large` / `empty_body` / `transport_error`），
    不携带对端内容。
  - `allow_private_hosts=True` 只给测试：本机假服务必然在回环地址上。
- `core/src/sora/gateway/adapters/qq_protocol.py`
  - `_event_identity` 抽出「谁发的、哪条」，被 `event_to_message` 与新增的
    `event_sender` 共用——**校验发送者必须先于下载**。
  - `event_media_sources(event)`：从 `d.attachments` 挑出 `image/*` 的候选
    （上限 4、URL 长度上限 2048、跳过控制字符），只给 URL 与媒体类型。
  - `event_to_message(..., attachments=...)`：允许**空文本 + 有附件**。
- `core/src/sora/gateway/config.py`：`IncomingMessage.text` 允许为空，
  由 `content_required` 保证「文本与附件不能同时为空」。
- `core/src/sora/gateway/adapters/qq_bot.py`：`_handle_event` 先取发送者、
  过白名单，再 `_collect_attachments`（下载 → 对象仓 → 引用）；
  `dropped_attachments` 计数进 `status()`。
- `core/src/sora/runtime/runs.py`
  - 空文本 + 有附件不再算空消息。
  - **带附件的消息不参与停放**：停放路径只搬文本，看图描述产不出来，
    「留到稍后回答」会变成「稍后看到一条空消息」。
- `tests/test_qq_inbound_media.py`（新增 28 条）：门本身（九种拒绝 + 四种
  体量/状态/空体）、事件解析（只认图片、上限、超长 URL）、接线（未授权不下载、
  引用成形、下载/存储失败只计数、提交给 Core 的消息带引用、纯图片消息空文本）。

## 语义

- **顺序即安全**：白名单在前，网络在后。未授权 openid 连一次下载都不触发。
- **取不回来的只丢那一条**：一张图失败不该让整条消息消失；全部取不到且没有
  文本时，事件被判无效并计数——不是替对方编一句话。
- 空文本是**事实**，不是占位：只有图片就是没有配文，用户行 `content` 就是空。
- 平台形状按官方事件文档实现（`attachments[].url` / `content_type`），
  **未与真实平台联调**；出站仍是纯文本。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_qq_inbound_media.py`
  → 28 passed。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_qq_inbound_media.py
  ../tests/test_vision_attachment.py` → 42 passed。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_qq_adapter.py
  ../tests/test_qq_protocol.py ../tests/test_gateway.py
  ../tests/test_inbound_message_chain.py` → 286 passed。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- `cd core && uv run python scripts/e2e_qq_pairing.py` → 7 步全 PASS
  （适配器状态多了一个计数字段，配对旅程不受影响）。
- 全量：`cd core && uv run pytest -q` → 4379 passed / 10 skipped / 0 failed。

## 诚实清单（未做项）

- **没和真实 QQ 平台联调**：事件形状按官方文档实现，测试用本机假服务与
  注入的下载口；真机是否给出同样的 `attachments` 字段是未验收项。
- ~~DNS 重绑定的残留窗口~~：已在 `media-fetch-pinned-dns-20261109.md`
  关闭（连接固定在已校验的地址上）。
- 语音与文件入站未做（各需要识别与存储两条不同的路）；出站仍是纯文本。
- 图片没有内容校验：`content_type` 由平台声明，Core 不解码、不判类型是否相符。
- 入站图片不生成缩略图，桌面端也没有图片查看器（壳只显示「图片」标记）。
