# 用 get_image 补取非 URL 图片段 — 2026-11-08

## 一手依据

`D:\SnowLuma\index.mjs` 的 `defineAction({name: "get_image"})`：参数
`file` / `file_id` 原样取自图片消息段，须在当前账号媒体缓存中存在；
`returnsSchema` 是 `mediaInfoSchema`，含 `file`、`url`（媒体下载地址，
图片地址可能为空）、`file_size`、`file_name`；缓存未命中返回
`ACTION_FAILED`。

## 改动

- `onebot_protocol.py`：`OneBotInbound` 增 `pending_image_files`，
  image 段里没有下载地址的 `file` / `file_id` 收进这个元组；
  新增 `get_image_action(file, echo)` 与 `image_url_from_response(payload)`，
  回包按 `retcode`、echo 前缀、`data` 形状逐项校验，下载地址仍走同一道
  URL 形状判定（https 或 loopback http），本地路径不读。
- `onebot_bot.py`：一条消息里每个缓存键各发一次动作，echo 聚合到同一条
  消息；回包到齐或等待超过 3 秒后，按已取到的下载地址派发。
  回包失败、地址为空、动作发送失败、超时都只计数，文本回合照常；
  连接关闭时丢弃还没派发的消息。`status()` 增
  `image_actions_sent` / `image_actions_resolved` / `image_actions_failed`。
  后台派发任务保留强引用直到完成。
- 同一条消息里重复出现的同一份字节只留一条附件引用：消息行的附件按
  `asset_id` 唯一，重复会让整条消息在构造处被拒。

## Verification（真实跑过的命令与读数）

- `test_onebot_channel.py` → **55 passed**（新增九条：动作与回包形状、
  非 URL 段解析、单图补到下载地址并写入对象仓、双图各发一次动作且
  回包到齐后一次派发、坏回包三类、超时不挂住消息、同字节只留一条引用）。
  既有 46 条保持绿。
- 受影响面 13 套件 → **196 passed**；ruff 全范围 → All checks passed。
- 全档 `uv run python scripts/verify_tree.py` → **VERIFY_TREE_OK 25 gate(s)**，
  退出码 0（1169.9s，`output/verify-tree-full-20261108-getimage.log`）；
  11 道门 + 14 条旅程全绿，内含全量 pytest **4519 passed / 10 skipped /
  0 failed**（837.30s）。
- 冻结产物重建：`build_core_exe.ps1` → BUILD_EXIT=0；
  `frozen_smoke.py` → FROZEN_SMOKE_OK；`perf_all.py --quick` →
  PERF_ALL_OK（无 stale artifact）。

## 诚实清单（未做项）

- `base64://` 数据段按缓存标识发动作，SnowLuma 未命中时计失败；
  段内字节直接解码后写入对象仓未做。
- 富媒体出站未接；真实 QQ 账号端到端仍需运行中的 SnowLuma 实例并登录。
