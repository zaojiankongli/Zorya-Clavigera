# OneBot 通道的真 Core 进程门禁 — 2026-11-08

## 缺口

此前所有 OneBot 测试都在 pytest 进程内装配 `LocalChannelGateway`，真 Core
进程的这一整条链没有被驱动过：环境变量 → `GatewayConfig.from_env` →
uvicorn 的 WS 监听 → `/onebot/ws` 路由 → `OneBotAdapter` →
`gateway.submit` → `RunController` → OneBot 动作。`verify_qq_channel.py`
为官方机器人路提供了这层证据，OneBot 路需要同等的一层。

## 脚本形状

`core/scripts/verify_onebot_channel.py`（`ONEBOT_CHANNEL_E2E_OK`）：

- 剥离继承的 `SORA_*`，只给离线模型、禁用的语音、网关开关与白名单、
  空闲的 `SORA_GATEWAY_PORT`、`SORA_ONEBOT_ENABLED` / `SORA_ONEBOT_TOKEN`；
  两个 token 走环境变量，不进 URL、日志或版本库。
- 用 `pin_scratch_root_or_force()` 固定临时根后启动真 Core 子进程
  （`python -m sora --data-dir … --cache-dir … --host 127.0.0.1 --port 0`）。
- 轮询网关端口直到可连，用 OneBot 同形客户端连 `/onebot/ws`，
  推一条私聊事件，读回一个 `send_private_msg` 动作。
- 断言动作名、目标 `user_id`、正文字数、`echo`；失败打印 Core 输出尾部，
  收尾关闭子进程。

## 门真的生效

脚本注册进 `verify_tree.py` 的 `GATES`（第 11 道门，`--structure` 层
自动包含），`tests/test_verify_tree_gate.py` 的数量固定与叙述同步。
真跑 `uv run python scripts/verify_tree.py --structure`：
**9 道结构门全绿、47.2s**，`== gateway_onebot_channel` 打印
`ONEBOT_CHANNEL_E2E_OK`，`VERIFY_TREE_STRUCTURE_OK 9 gate(s)`。

## Verification（真实跑过的命令与读数）

- `uv run python scripts/verify_onebot_channel.py` → `ONEBOT_CHANNEL_E2E_OK`
  （真 Core 子进程，回复动作 `send_private_msg`、目标 12345、正文 60 字）。
- `verify_tree.py --structure` → 9 道门全绿，退出码 0。
- `test_verify_tree_gate.py` / `test_performance_catalog.py` /
  `test_temp_root.py` → **88 passed**；单跑 `test_verify_tree_gate.py` → 40 passed。
- ruff 全范围 → All checks passed。
- 全量：`cd core && uv run pytest -q` → **4477 passed / 10 skipped / 0 failed**，
  退出码 0（15:52，`output/suite-20261108-drill.log`）。
- `perf_all.py --quick` → PERF_ALL_OK（无 stale artifact；本片未改
  `core/src/sora`，冻结产物保持新鲜）。

## 诚实清单（未做项）

- 客户端是 OneBot 同形客户端；真实 QQ 账号端到端仍需运行中的 SnowLuma。
- 语音段、视频/文件段、富媒体出站与 `get_image` 取回其它 image 形状未接。
- 脚本每次在 `dist/_onebot_channel_drill` 重建数据根，不清理历史产物。
