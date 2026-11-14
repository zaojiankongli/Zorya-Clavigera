# OneBot 语音/视频/文件段的存储路 — 2026-11-08

backlog 里「语音与文件入站」标注需要识别与存储两条不同的路。本篇做
**存储路**：OneBot 的 `record` / `video` / `file` 段按已知 URL 形状取回
字节、写进对象仓、在消息行留下引用；识别与转写由后续能力补上。

## 改动

- `onebot_protocol.py`：`OneBotInbound` 增 `media_sources`（URL 与媒体
  标注的二元组）。段类型映射 `record → audio/onebot`、
  `video → video/onebot`、`file → application/octet-stream`；子类型写
  OneBot 来源，编码格式未识别。图片与媒体段合计受 `MAX_ATTACHMENTS`
  约束，非 http(s) URL（本地路径、`base64://`）在解析层跳过。
  只有媒体段、没有文本也是合法消息。
- `onebot_bot.py`：`_collect_images` 收束为 `_collect_media`，图片与
  三类媒体段走同一条「下载门 → 对象仓」路径；下载或写入失败只计
  `dropped_attachments`，文本回合照常。
- `gateway/config.py` 的 `IncomingMessage.modality` 按附件类型取词：
  图片 → `image`，音频 → `voice`，纯文本与未识别媒体 → `text`。
  既有官方 QQ 图片入站与桌面图片消息的读数保持不变。

## Verification（真实跑过的命令与读数）

- `test_onebot_channel.py` → **38 passed**（新增五条：媒体段解析与上限、
  只有媒体段的消息合法、`modality` 按附件类型、真 HTTP 服务 + 真对象仓
  的语音段写入磁盘且消息行 `modality=voice`、下载失败时文本回合照常且
  不写失败引用）。
- 受影响面 14 套件合验（inbound_message_chain / gateway / asset_get /
  object_content_dedup / qq_inbound_media / qq_adapter / qq_protocol /
  protocol_surface / command_surface_inventory / architecture_layers /
  adr_packages / core_context_contract / gateway_error_text_covers_codes /
  onebot_channel）→ **392 passed**。
- ruff 全范围 → All checks passed。
- 全档 `uv run python scripts/verify_tree.py` → **VERIFY_TREE_OK 25 gate(s)**，
  退出码 0（1449.9s，`output/verify-tree-full-20261108-media.log`）；
  11 道门 + 14 条旅程全绿，内含全量 pytest（1024.7s）。
- 冻结产物重建：`build_core_exe.ps1` → BUILD_EXIT=0；
  `frozen_smoke.py` → FROZEN_SMOKE_OK；`perf_all.py --quick` →
  PERF_ALL_OK（无 stale artifact）。

## 诚实清单（未做项）

- 识别与转写未做：`audio/onebot` 只说明字节来自 OneBot 语音段，
  Core 不解析编码、不生成文本。
- 段里的本地路径与 `base64://` 数据不下载；按 `get_image` 等动作取回
  字节需要核实返回形状。
- `video/onebot` 与文件段的 `modality` 记为 `text`（`messages.modality`
  词表里没有视频/文件对应的值），字节与引用仍在对象仓和消息行里。
- 富媒体出站（她发图/文件给你）未接；真实 QQ 账号端到端仍需运行中的
  SnowLuma 实例。
