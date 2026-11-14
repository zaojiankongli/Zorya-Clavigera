# 群 @ 判定复用连接上见过的 self_id — 2026-11-08

## 缺口

P-396 的群 @ 过滤按事件的 `self_id` 判定 `at` 段是否指向她；事件缺这个
字段时保守地按未命中处理。同一条 SnowLuma 连接上，别的事件明明带过
`self_id`，偶发缺字段的群事件仍会被计为 `group_unmentioned`，
用户的话没有进入 Core。

## 改动

- `onebot_protocol.py` 的 `parse_message_event` 增 `known_self_id` 可选参数：
  事件自己带 `self_id` 时优先用它，缺字段时取调用方给的值；两者都没有
  仍按未命中处理，保守边界不变。
- `onebot_bot.py`：按连接缓存事件自带的 `self_id`（脏值不覆盖已有读数），
  解析事件时把缓存值传进去；连接关闭时清掉缓存。缓存只在同一条
  WebSocket 连接内有效，不跨连接、不写库。
- 产品行为只在「同一连接上先前见过 self_id」这一条件下变化；
  连接建立后从未见过 `self_id` 时仍保守拒绝。

## Verification（真实跑过的命令与读数）

- `test_onebot_channel.py` → **33 passed**（新增三条：协议层
  `known_self_id` 生效、真 WS 里先见过 self_id 的群事件按 @ 命中处理、
  连接上完全没有 self_id 时仍被过滤）。既有 30 条全部保持绿。
- ruff 全范围 → All checks passed。
- 全档 `uv run python scripts/verify_tree.py` → **VERIFY_TREE_OK 25 gate(s)**，
  退出码 0（1517.3s，`output/verify-tree-full-20261108-selfid.log`）；
  11 道门 + 14 条旅程全绿，内含全量 pytest（1123.7s）。
- 冻结产物重建：`build_core_exe.ps1` → BUILD_EXIT=0；
  `frozen_smoke.py` → FROZEN_SMOKE_OK。

## 诚实清单（未做项）

- 连接建立时没有主动调用 `get_login_info` 查询账号；Core 只用事件里
  出现过的 `self_id`。
- 真实 QQ 账号端到端仍需运行中的 SnowLuma 实例。
- 语音段、视频/文件段、富媒体出站与 `get_image` 取回其它 image 形状未接。
