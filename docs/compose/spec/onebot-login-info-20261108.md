# 按需查询 OneBot 登录账号 — 2026-11-08

P-401 让群 @ 判定复用连接上见过的 `self_id`，诚实清单留着「连接建立时
没有主动调用 `get_login_info` 查询账号；Core 只用事件里出现过的
`self_id`」。本篇用 OneBot v11 的标准动作把这一条收口。

## 改动

- `onebot_protocol.py` 增 `login_info_action(echo)` 与
  `self_id_from_login_info(payload)`，回包按 `retcode`、echo 前缀与
  `data.user_id` 逐项校验，脏形状返回空值。
- `onebot_bot.py`：群事件没有命中 @ 且这条连接上还没有 `self_id` 时，
  发一次 `get_login_info`；回包到达后把 `user_id` 写进连接缓存，
  同一连接上后续缺 `self_id` 的群事件就能判定 `at` 指向谁。
  同一连接只查询一次，回包里的 QQ 号不进读数或日志，
  `status()` 只增一个 `login_info_count` 计数；动作发送失败沿用
  `send_failed` 错误码。
- 触发查询的那条群事件仍按未命中处理，只计数、不开回合；
  查询为后续事件准备判定依据。

## Verification（真实跑过的命令与读数）

- `test_onebot_channel.py` → **46 passed**（新增三条：标准动作形状与
  回包解析的正负对照、真 WS 里回包到达后缺字段群事件拿到
  `send_group_msg`、同一连接只查询一次；既有负对照同步固定第一条
  群事件仍被保守过滤）。
- 受影响面 16 套件（含 architecture_layers / core_context_contract /
  adr_packages / protocol_surface / gateway_error_text_covers_codes /
  voice_ports / provider_env_schema / progress_index_current）→
  **195 passed**。
- ruff 全范围 → All checks passed。
- 全档 `uv run python scripts/verify_tree.py` → **VERIFY_TREE_OK 25 gate(s)**，
  退出码 0（1154.9s，`output/verify-tree-full-20261108-login.log`）；
  11 道门 + 14 条旅程全绿，内含全量 pytest（828.1s）。
- 冻结产物重建：`build_core_exe.ps1` → BUILD_EXIT=0；
  `frozen_smoke.py` → FROZEN_SMOKE_OK；`perf_all.py --quick` →
  PERF_ALL_OK（无 stale artifact）。

## 诚实清单（未做项）

- 视频与文件段只有存储路；`get_image` 取回其它 image 形状未接。
- 富媒体出站未接；真实 QQ 账号端到端仍需运行中的 SnowLuma 实例。
