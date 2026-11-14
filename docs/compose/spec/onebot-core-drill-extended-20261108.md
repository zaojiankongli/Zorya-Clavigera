# 真 Core 进程门禁扩展到四段旅程 — 2026-11-08

P-398 建的第 11 道 `verify_tree` 门只驱动一条文本私聊。此后通道陆续接上
按需查询登录账号、群 @ 判定、语音段入站等能力，这些在 pytest 进程内装配
里验过，在真 Core 子进程这一层还没有走到。本篇把门扩成四段旅程。

## 脚本形状

`core/scripts/verify_onebot_channel.py`（marker 仍为
`ONEBOT_CHANNEL_E2E_OK`）：

1. 文本私聊：事件不带 `self_id`（私聊恒命中），读回
   `send_private_msg`，核对动作名、目标、正文与 echo。
2. 登录查询与群 @：发一条缺 `self_id` 的群事件，适配器发
   `get_login_info`；客户端回 `user_id=88888` 的回包后，
   再发缺 `self_id` 且 @ 到 88888 的群事件，读回 `send_group_msg`。
   第一段事件不带 `self_id`，连接缓存保持为空，查询路径才会真正被驱动。
3. 不带 @ 的群消息：紧接着发一条私聊，下一条 WS 帧必须是私聊回复；
   群消息若被错误接受会先出现 `send_group_msg`。
4. 语音段入站：真本机 HTTP 服务返回字节，事件带 `record` 段 URL，
   读回 `send_private_msg`。ASR 未配置时适配器标注未能转写，回合照常。

逐段打印实测到的动作名，把问题收集成列表，任一项不满足则退出码 1；
收尾关闭 Core 子进程与媒体服务，并打印 Core 输出尾部。

## Verification（真实跑过的命令与读数）

- `uv run python scripts/verify_onebot_channel.py` →
  `ONEBOT_CHANNEL_E2E_OK`，退出码 0。四段读数：
  `send_private_msg` → `get_login_info` → `send_group_msg` →
  `send_private_msg`（负对照）→ `send_private_msg`（语音段）。
- `verify_tree.py --structure` → VERIFY_TREE_STRUCTURE_OK 9 gate(s)
  （33.5s，含扩展后的 `gateway_onebot_channel`）。
- `test_temp_root` / `test_verify_tree_gate` / `test_performance_catalog` /
  `test_progress_index_current` 与结构层 → **92 passed**；
  ruff 全范围 → All checks passed。
- 全档 `uv run python scripts/verify_tree.py` → **VERIFY_TREE_OK 25 gate(s)**，
  退出码 0（1151.3s，`output/verify-tree-full-20261108-drill-final.log`）；
  11 道门 + 14 条旅程全绿，内含全量 pytest（827.3s）与
  `e2e_inner_space`（93.1s）。
- `perf_all.py --quick` → PERF_ALL_OK（无 stale artifact；本片未改
  `core/src/sora`，冻结产物保持新鲜）。
- 全档里 `e2e_inner_space` 的刷新取样以一行
  `article.chat-row[data-message-id]` 出现为前提：连接状态与消息行填充
  分开等待。单跑该旅程两次 → `INNER_SPACE_E2E_OK 67 step(s)`；
  `shell_lint.py` → SHELL_LINT_OK。

## 诚实清单（未做项）

- 门在进程外只能看到动作帧；对象仓字节与消息行内容由 pytest 的
  真 HTTP 服务 + 真对象仓用例覆盖。
- 主动开口没有进程外触发源，仍由 pytest 的 `ctx.emit` 用例覆盖。
- 富媒体出站、`get_image` 取回其它 image 形状未接；真实 QQ 账号
  端到端仍需运行中的 SnowLuma 实例。
