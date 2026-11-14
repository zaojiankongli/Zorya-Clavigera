# SnowLuma 接入自检 — 2026-11-08

真实 QQ 账号端到端是当前唯一的外部门槛。本篇加一个只读脚本，让用户启动
SnowLuma 与 Core 之后能立刻确认「两边是否接得上」，并拿到具体哪一项不对。

## 脚本

`core/scripts/check_onebot_bridge.py`（`ONEBOT_BRIDGE_CHECK_OK`）：

- 默认读 `D:\SnowLuma\config\onebot.json`，可用 `--config` 覆盖；
  `--port` 默认 18791，与 `SORA_GATEWAY_PORT` 一致。
- 检查 `networks.wsClients` 里是否存在指向
  `ws://127.0.0.1:<port>/onebot/ws` 的条目，并核对 `enabled`、
  `role=Universal`、`messageFormat=array`、`accessToken` 与本机的
  `SORA_ONEBOT_TOKEN`（环境变量或 provider-env 文件）一致。
  token 用 `secrets.compare_digest` 比较，输出里不出现 token 值。
- 非 `--config-only` 时探测 Core 网关 TCP 端口是否可连。
  `--config-only` 适合 Core 尚未启动时只核对配置。
- 不修改任何文件，不建立连接之外的网络请求，逐项打印 `ok` / `FAIL`，
  失败时退出码 1 并打印问题数。

## 本机当前读数

`uv run python scripts/check_onebot_bridge.py --config-only` →
`ONEBOT_BRIDGE_CHECK_FAILED 1 problem(s)`：配置文件与 JSON 都正常，
`wsClients` 里只有一条连 AstrBot 的条目，尚无指向 Core 的 `sora` 条目。
总览文档 `onebot-channel-overview-20261108.md` 里有可直接复制的配置片段；
加好之后同一条命令应转为 `ONEBOT_BRIDGE_CHECK_OK`。

## 为什么不注册进 verify_tree

脚本依赖用户本机的 SnowLuma 部署与登录态；没有这个外部条件时它必须报
缺配置。把它放进全档门会让没有 SnowLuma 的机器每次都红，等于门在说谎。
它作为按需运行的接入自检，配合文档里的配置步骤使用。

## Verification（真实跑过的命令与读数）

- `tests/test_check_onebot_bridge.py` → **10 passed**：完整配置全项通过、
  四类坏字段各自点名失败项、缺 sora 条目、坏 JSON 与缺 wsClients、
  本机 token 缺失、真 socket 监听的端口探测、退出码跟随检查结果、
  token 不进输出。
- `test_temp_root` / `test_verify_tree_gate` / `test_performance_catalog` /
  `test_progress_index_current` 与自检测试合跑 → **102 passed**。
- 全量 `cd core && uv run pytest -q` → **4499 passed / 10 skipped / 0 failed**，
  退出码 0（13:03，`output/suite-20261108-selfcheck.log`）。
- `perf_all.py --quick` → PERF_ALL_OK（无 stale artifact；本片未改
  `core/src/sora`，冻结产物保持新鲜）。
- ruff 全范围 → All checks passed；`doc_claims.py` → DOC_CLAIMS_OK。
- 本机真跑：`ONEBOT_BRIDGE_CHECK_FAILED 1 problem(s)`（缺 sora 条目），
  退出码 1，诊断可读。

## 诚实清单（未做项）

- 脚本只核对配置与端口可达，不验证账号登录或消息收发；真实 QQ 账号
  端到端仍需运行中的 SnowLuma 实例。
- 富媒体出站、语音识别与转写、`get_image` 取回其它 image 形状未接。
