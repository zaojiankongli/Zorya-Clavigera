# OneBot 图片入站端到端：真 HTTP 服务、真对象仓、真消息行 — 2026-11-08

上一片（P-394）接通了 SnowLuma / OneBot 的文本收发，图片段只做了协议层
解析。本篇把图片入站从「解析」推到「字节写入对象仓 + 消息行引用 + 真回复」，
并补上一条同机部署要用的规则：本机媒体代理/转存服务以
`http://127.0.0.1:<port>/…` 提供图片时，下载门与协议层都认这个形状。

## 修的两处规则

- `media_fetch.py::_parse_target`：明文 `http` 只放行 loopback 主机名
  （`127.0.0.1` / `localhost` / `::1`），公网 http 仍以
  `https_required` 拒绝。loopback 过了 scheme 判定后还要过全局地址门，
  生产路径的 `_guard` 会判成 `host_not_global`——放宽的只是「本机转存
  资源能被显式注入的测试取回」，内网探测口没有打开。
  `test_qq_inbound_media.py` 增加两条负对照固定这一点。
- `onebot_protocol.py::_url()`：与下载门同一约束，公网 http 在协议边界
  就跳过（原先是「收进来、下载门拒、计入 dropped_attachments」的静默
  丢图），本机明文 http 按 loopback 主机名放行。
  `http://127.0.0.1.evil.com/…` 这类形近域名同样被拒。

## 端到端验证的形状（全真实组件）

- 真 `ThreadingHTTPServer` 绑定 `127.0.0.1:0`，`/a.png` 返回真实 PNG
  字节，`/missing.png` 返回 403；
- 真 uvicorn（websocket）+ 真 Core（`LocalChannelGateway`、`RunController`、
  `ConversationStore`）+ 真 `LocalObjectStore`（Vault 加密后写入磁盘）；
- 本地 OneBot 客户端只负责发事件 JSON、收动作 JSON（协议对端）。

成功路径断言：消息行的 `media_assets[0].object_key` 是 `sha256` 内容寻址
键、`media_type == "image/png"`，磁盘文件存在且经 `open_bytes` 解密读回
逐字节等于对端 PNG，`dropped_attachments == 0`，回复动作正文含用户文本。
失败路径断言：403 只让 `dropped_attachments == 1`，文本回合照常拿到回复，
消息行不带失败附件引用。

## Verification（真实跑过的命令与读数）

- `test_onebot_channel.py` → **14 passed**（原 11 条 + http 形状、图片写入对象仓、
  下载失败三条）。
- `test_onebot_channel.py` + `test_qq_inbound_media.py` → **46 passed**。
- 受影响面 11 套件合验（qq_adapter / qq_protocol / gateway /
  inbound_message_chain / asset_get / object_content_dedup / onebot_channel /
  qq_inbound_media / adr_packages / architecture_layers /
  gateway_error_text_covers_codes）→ **359 passed**。
- ruff 全范围 → All checks passed。
- 全量：`cd core && uv run pytest -q` → **4465 passed / 10 skipped / 0 failed**，
  退出码 0（14:53，`output/suite-20261108-image.log`）。
- 冻结产物重建：`build_core_exe.ps1` → BUILD_EXIT=0；
  `frozen_smoke.py` → FROZEN_SMOKE_OK（READY / db_ok / hello.ack / 无 token 泄漏）。
- `perf_all.py --quick` → PERF_ALL_OK（无 stale artifact）。

## 诚实清单（未做项）

- OneBot 的 image 段还可能给本地文件路径、`base64://` 数据或会过期的
  QQ CDN 下载链接；当前只接受 http(s) URL，其它形状计入
  `dropped_attachments`。按 OneBot 的 `get_image` 动作取回字节是下一步。
- 语音段（record）、视频/文件段、富媒体出站仍未接入。
- 真实 QQ 账号端到端仍需一个运行中的 SnowLuma 实例。
- 图片段 `media_type` 用 `image/png` 兜底（OneBot image 段不给
  content_type）；看图端口只认 `image/` 前缀。
- 本机 http 只允许 loopback 主机名；生产门对非全局地址仍拒绝。
