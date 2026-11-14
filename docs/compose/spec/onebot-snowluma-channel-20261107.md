# SnowLuma / OneBot v11 通道接入 — 2026-11-07

## 决定

QQ 连接不再自己实现协议：Core 只提供 **OneBot v11 反向 WebSocket** 接入点，
QQ 原生会话到 OneBot 的转换由现成项目 SnowLuma 承担。本机已部署
`D:\SnowLuma`（`launcher.bat`、`config\onebot.json`、三个账号的
`config\onebot_<uin>.json`），`onebot.json` 里已有一个连 AstrBot 的
`wsClients` 条目（Universal role、`messageFormat: "array"`）。官方
机器人适配器保留，两条通道并存，按账号标识进入同一张 claim 表。

## 接入现成项目的依据

一手核实（SnowLuma 仓库首页、SDK README、官方消息类型页）：

- SnowLuma 把 QQ 客户端会话转成 OneBot v11 动作与事件，支持文本、图片、
  语音、视频、文件；多账号、WebUI、SDK、MCP 都齐备。
- QQ 官方开放平台的单聊主动消息每月 4 条/用户、被动回复单聊 60 分钟
  4 条/群 5 分钟 5 条；SnowLuma/OneBot 没有这层限制，「她主动找你」
  才不受窗口约束。
- 官方平台的富媒体要两段式（files 上传拿 file_info → msg_type=7），
  OneBot 的消息段直接带媒体。
- SnowLuma 是源码可见**非商业**许可（不是 OSI 开源），二进制另有 EULA；
  不随本产品分发，由用户自行下载运行。非官方协议有账号风控风险，
  由使用者承担。

## 实现

- `provider_env.py` 增四个声明（唯一真源）：`SORA_ONEBOT_ENABLED`
  （开关，默认关）、`SORA_ONEBOT_TOKEN`（DPAPI 加密保存，不进 URL/日志/
  IPC）、`SORA_ONEBOT_ACCOUNT_ID`（默认 `onebot`）、
  `SORA_ONEBOT_ALLOWED_SENDERS`（逗号分隔，空表示接受这条已鉴权连接上的
  全部发送者）。`generate_provider_env.py` 重生成 Rust 白名单与设置页表单，
  两个 checked-in 产物零漂移。
- `gateway/config.py`：`Channel` 词表加 `onebot`；`OneBotConfig.from_env()`
  默认关；显式启用却缺 token 是**可见错误**（`invalid_token`），不开监听。
- `gateway/adapters/onebot_protocol.py`（纯函数、无网络）：OneBot v11
  事件解析（array 段的 text/image、string 兼容、私聊/群聊映射、脏事件
  `None`、文本按 `MAX_TEXT_CHARS` 截断）与动作构造
  （`send_private_msg`/`send_group_msg` + echo）。
- `gateway/adapters/onebot_bot.py`：反向 WS 适配器。`Authorization: Bearer`
  鉴权 + loopback 校验（ADR-06）；事件 → `IncomingMessage` →
  同一个 `gateway.submit`（claim/去重/运行时与官方路共用）→ 回复动作。
  图片 URL 走 `media_fetch` 的 SSRF 门再写入对象仓；有界 `_delivered` 防
  重推造成第二条气泡；状态读数只有计数与错误码。
- 状态读数与 QQ 适配器同形（`connected` / `error` / 计数），壳的渠道
  面板增加「SnowLuma / OneBot」一行，连接与错误在界面上看得见。
- 接线：`service.py` 注册适配器，启用时 uvicorn 用 `ws="auto"`；
  `http.py` 加 `/onebot/ws` 路由，未启用直接 1008 拒绝。
  未启用时 uvicorn 保持 `ws="none"`，监听面不变。

## SnowLuma 侧配置（用户做一次）

在 `D:\SnowLuma\config\onebot.json` 的 `networks.wsClients` 数组里加一项：

```json
{
  "name": "sora",
  "enabled": true,
  "url": "ws://127.0.0.1:18791/onebot/ws",
  "role": "Universal",
  "accessToken": "<与 SORA_ONEBOT_TOKEN 相同>",
  "reconnectIntervalMs": 5000,
  "messageFormat": "array",
  "reportSelfMessage": false
}
```

`18791` 是网关默认端口（`GatewayConfig.port`）。token 走 Authorization
头，不进 URL。设置页「自定义 Provider 配置」里填好四个 OneBot 字段后
重启 Core 即生效。

## Verification（真实跑过的命令与读数）

- `tests/test_onebot_channel.py` → **11 passed**：协议单测（私聊/群、
  array/string、图片 URL 上限、脏事件、截断、动作与 echo、配置默认关/
  半配置可见错误/token 不进 repr）＋**真 uvicorn（websockets）+ 真 Core**
  的 WS 旅程：带 token 连入 → 一条 OneBot 私聊事件 → 收到
  `send_private_msg` 动作、正文含回复、`accepted=1/sent=1`；不带 token
  的连接被拒（负对照）。
- 结构与受影响面合验（gateway / qq_protocol / qq_adapter /
  qq_inbound_media / provider_env_schema / provider_env_file /
  architecture_layers / command_surface_inventory / adr_packages /
  adr_tables / ddl_single_source / ipc_dispatch）→ **366 passed**。
- `shell_lint.py` → SHELL_LINT_OK；`shell_build.py` → SHELL_BUILD_OK；
  `e2e_ui.py` → **32 步 PASS**（渠道面板加行后的真实浏览器旅程）。
- 冻结产物重建：`build_core_exe.ps1` → BUILD_EXIT=0；
  `frozen_smoke.py` → FROZEN_SMOKE_OK（READY / db_ok / hello.ack / 无 token 泄漏）。
- ruff 全范围 → All checks passed；`doc_claims.py` → DOC_CLAIMS_OK；
  `test_gateway_error_text_covers_codes.py` 用新增的两个错误码
  （`answer_failed`、`invalid_account_id`）反向核对了中文文案门。
- 全量：`cd core && uv run pytest -q` → **4460 passed / 10 skipped / 0 failed**，
  退出码 0（14:35，`output/suite-20261108-final.log`）。
- `perf_all.py --quick` → PERF_ALL_OK（20 步，1 个既有 known failure
  `privacy-restore-drill` 与本片无关；无 stale artifact）。

## 诚实清单（未做项）

- **真实 QQ 账号端到端未验收**：需要一个正在运行且已登录的 SnowLuma
  实例，按上面的配置连到 Core。本片的真 WS 旅程用的是同形客户端。
- 语音段（record）、视频/文件段、富媒体出站（她发图/文件给你）尚未
  接入：OneBot 段类型多，逐个支持等于第二套协议实现；下一片按需要加。
- 群消息目前接受全部群事件（没有 @ 过滤）；`SORA_ONEBOT_ALLOWED_SENDERS`
  可按 QQ 号收窄。
- 图片段的 `media_type` 用 `image/png` 兜底（OneBot image 段不给
  content_type）；看图端口只认 `image/` 前缀，不影响看图，历史里的
  类型标注与原始类型不同。图片入站的写入对象仓与消息行证据见
  `onebot-image-inbound-20261108.md`。
- 官方机器人适配器保留原样；两条通道的 claim 按 `account_id` 隔离。
- SnowLuma 的许可与账号风险由使用者自行判断；本产品不分发其二进制。
