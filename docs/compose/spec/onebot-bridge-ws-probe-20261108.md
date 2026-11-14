# 接入自检的真 WS 握手探测 — 2026-11-08

接入自检包含配置核对、TCP 端口探测与 `/onebot/ws` 路由的真 WS 握手探测。
端口可连只是网络层的事实；这条路由是否真的存在、是否按 token 鉴权，
要用一次握手来量。

## 改动

- `core/scripts/check_onebot_bridge.py` 的默认模式在端口探测之后，
  用 `websockets` 客户端连 `ws://127.0.0.1:<port>/onebot/ws`：
  匿名连接须被服务端以 1008 关闭，带本机 token 的连接须能建立并保持；
  路由不可达、没有 token、匿名连接被接受时各自给出具体诊断。
  token 用 `secrets.compare_digest` 比较，输出里不出现 token 值。
  `--config-only` 只核对配置，不发起网络探测。
- 脚本仍为只读：不修改 SnowLuma 配置，不写任何文件。
  逐项打印 `ok` / `FAIL`，失败时退出码 1 并打印问题数。
  `ONEBOT_BRIDGE_CHECK_OK` 是这个门的通过标记。

## 本机当前读数

`uv run python scripts/check_onebot_bridge.py` →
`ONEBOT_BRIDGE_CHECK_FAILED 4 problem(s)`，退出码 1：配置里尚无指向
Core 的 `sora` 条目，`18791` 端口没有 Core 监听，WS 路由不可达，
本机也没有配置 `SORA_ONEBOT_TOKEN`。四项诊断各自点名具体原因。
总览文档 `onebot-channel-overview-20261108.md` 里有可复制的配置片段；
填好配置并启动 Core 后，同一条命令应转为 `ONEBOT_BRIDGE_CHECK_OK`。

## Verification（真实跑过的命令与读数）

- `tests/test_check_onebot_bridge.py` → **13 passed**（新增三条真 WS
  服务用例：匿名被 1008 关闭且带 token 能建连、路由不鉴权时点名失败、
  TCP 端口开着却没有 WS 路由时两项都报出来）。既有 10 条保持绿。
- `test_temp_root` / `test_verify_tree_gate` / `test_performance_catalog` /
  `test_progress_index_current` 与自检测试合跑 → **105 passed**。
- ruff 全范围 → All checks passed；`doc_claims.py` → DOC_CLAIMS_OK。
- 全档 `uv run python scripts/verify_tree.py` → **VERIFY_TREE_OK 25 gate(s)**，
  退出码 0（1157.4s，`output/verify-tree-full-20261108-wsprobe.log`）；
  11 道门 + 14 条旅程全绿，内含全量 pytest（831.7s）。
- `perf_all.py --quick` → PERF_ALL_OK（无 stale artifact；本片未改
  `core/src/sora`，冻结产物保持新鲜）。

## 诚实清单（未做项）

- 脚本只核对配置、端口与握手，不验证 QQ 账号登录或消息收发；
  真实 QQ 账号端到端仍需运行中的 SnowLuma 实例。
- 富媒体出站、`get_image` 取回其它 image 形状未接。
