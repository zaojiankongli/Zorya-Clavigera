# base64 内联图片段直接写入对象仓 — 2026-11-08

OneBot v11 的 image 段允许用 `base64://` 直接携带字节。P-412 接了缓存键
形状（发 `get_image` 换下载地址）；内联字节不需要动作回包，也不需要
下载门，本片把它直接写入对象仓。

## 改动

- `onebot_protocol.py` 增 `decode_inline_image`：用标准库
  `base64.b64decode(..., validate=True)` 解码，字节上限与对象仓上传口
  同用 `MAX_ASSET_BYTES`；脏编码、空段、超大段返回空值。
  `OneBotInbound` 增 `inline_image_bytes`。image 段优先按内联解码，
  解码失败的 `base64://` 段既不进内联列表，也不当缓存键发动作；
  图片 URL、内联字节、待查缓存键、其它媒体段合计受 `MAX_ATTACHMENTS` 约束。
- `onebot_bot.py` 的 `_collect_media` 把内联字节直接交给
  `store_asset(media_type="image/png")`，与下载门共用同一套
  `asset_id` 去重和失败计数；`status()` 增 `inline_images_seen`。
  内联段与待查缓存键可以出现在同一条消息里，回包到齐后合成一个回合。

## Verification（真实跑过的命令与读数）

- `test_onebot_channel.py` → **59 passed**（新增四条：解码形状与总数上限、
  内联段不发动作帧且字节写入对象仓、内联段与缓存键段回包后合成一个回合、
  脏 base64 段只走文本回合）。既有 55 条保持绿。
- 受影响面 13 套件 → **200 passed**；ruff 全范围 → All checks passed。
- 全档 `uv run python scripts/verify_tree.py` → **VERIFY_TREE_OK 25 gate(s)**，
  退出码 0（1181.1s，`output/verify-tree-full-20261108-inline.log`）；
  11 道门 + 14 条旅程全绿，内含全量 pytest **4523 passed / 10 skipped /
  0 failed**（849.15s）。
- 冻结产物重建：`build_core_exe.ps1` → BUILD_EXIT=0；
  `frozen_smoke.py` → FROZEN_SMOKE_OK；`perf_all.py --quick` →
  PERF_ALL_OK（无 stale artifact）。

## 诚实清单（未做项）

- 富媒体出站未接；真实 QQ 账号端到端仍需运行中的 SnowLuma 实例并登录。
- 过期链接重试未接：链接失效时只计 `dropped_attachments`。
