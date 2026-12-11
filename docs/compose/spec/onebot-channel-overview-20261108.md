# SnowLuma / OneBot 通道接入与验收清单 — 2026-11-08

Core 为 QQ 会话提供 OneBot v11 反向 WebSocket 接入点，上游协议转换由项目
SnowLuma 负责。官方机器人适配器继续保留，两条通道共用同一套认领记录与运行时。
本机部署在 `D:\SnowLuma`（包含 `launcher.bat`、`config\onebot.json` 与账号配置）。

## 配置（唯一声明在 `core/src/sora/provider_env.py`）

| 变量 | 作用 | 默认 |
|---|---|---|
| `SORA_ONEBOT_ENABLED` | 打开 `/onebot/ws` 监听 | 关 |
| `SORA_ONEBOT_TOKEN` | 连接鉴权（DPAPI 加密保存，不进 URL/日志/IPC） | 空 |
| `SORA_ONEBOT_ACCOUNT_ID` | claim 的账号维度 | `onebot` |
| `SORA_ONEBOT_ALLOWED_SENDERS` | 允许进入 Core 的 QQ 号 | 空（连接已由 token 把关） |
| `SORA_ONEBOT_OWNER_ID` | 主人的 QQ 号；别人私聊走 `person:onebot:<QQ号>` 单独记忆 | 空（所有私聊按主人处理） |
| `SORA_ONEBOT_GROUP_REQUIRE_AT` | 群消息须 @ 到她 | 开 |
| `SORA_ONEBOT_PROACTIVE` | 把主动开口发到最近私聊的 QQ 号 | 关 |
| `SORA_ONEBOT_PROACTIVE_GROUP_ID` | 同一句主动消息也发到这个群 | 空（只发私聊） |

生成命令：`uv run python scripts/generate_provider_env.py`，同时写出
Rust 白名单与设置页表单。

## SnowLuma 侧配置

在 `D:\SnowLuma\config\onebot.json` 的 `networks.wsClients` 加一项：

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

`18791` 是网关默认端口（`SORA_GATEWAY_PORT` 可改）。设置页填好字段后
重启 Core 生效。配置是否对得上，用
`uv run python scripts/check_onebot_bridge.py` 自检；默认模式还会核对
`/onebot/ws` 路由的 WS 握手，Core 尚未启动时加 `--config-only` 只核对
配置。

## 已接通的能力

| 切片 | 能力 |
|---|---|
| `onebot-snowluma-channel-20261107.md`（P-394） | 文本私聊/群聊收发、Bearer 鉴权、图片段 URL、动作回包、渠道面板读数 |
| `onebot-image-inbound-20261108.md`（P-395） | 图片入站端到端：真本机 HTTP 服务 → 真对象仓 → 消息行引用 → 真回复 |
| `onebot-group-mention-and-api-errors-20261108.md`（P-396） | 群消息 @ 过滤、动作回包失败可见 |
| `onebot-proactive-20261108.md`（P-397） | 主动开口发到最近私聊的 QQ 号（默认关、同一条只发一次） |
| `onebot-core-process-drill-20261108.md`（P-398） | 真 Core 进程端到端门禁，`verify_tree` 第 11 道门 |
| `onebot-proactive-group-20261108.md`（P-400） | 主动开口的群目标（显式群号） |
| `onebot-self-id-cache-20261108.md`（P-401） | 群 @ 判定复用连接上见过的 `self_id` |
| `onebot-media-segments-20261108.md`（P-402） | 语音/视频/文件段的存储路，`modality` 按附件类型 |
| `onebot-bridge-selfcheck-20261108.md`（P-403） | 只读接入自检脚本 |
| `onebot-voice-transcription-20261108.md`（P-404） | 语音段识别路：真 ASR Provider 或诚实标注未能转写 |
| `onebot-login-info-20261108.md`（P-405） | 按需查询登录账号补齐 `self_id` |
| `onebot-core-drill-extended-20261108.md`（P-406） | 第 11 道门扩成四段真 Core 旅程 |
| `onebot-bridge-ws-probe-20261108.md`（P-407） | 自检加真 WS 握手探测 |
| `onebot-get-image-lookup-20261108.md`（P-412） | 用 `get_image` 补取非 URL 图片段 |
| `onebot-inline-image-20261108.md`（P-413） | `base64://` 内联图片段直接写入对象仓 |
| `onebot-get-record-transcode-20261108.md`（P-414） | 语音缓存键经 `get_record` 转成 WAV 后交给 ASR |
| `onebot-rich-media-outbound-20261108.md`（P-415） | 助手回复的媒体资产经网关回到 OneBot，message 是文本段加媒体段的数组 |
| `onebot-expired-url-retry-20261109.md`（P-416） | 失效图片直链经 `get_image` 重试补取，成功下载后恢复附件引用 |
| `onebot-owner-and-person-scope-20261123.md` | 主人 / 朋友 / 群三种作用域；群 @ 与别人私聊不再写主人的记忆 |
| `onebot-group-context-20261123.md` | 没叫到她的群消息进群历史；引用、@别人、表情进正文；回复她 = 叫她；@全体不再叫她 |
| `onebot-delivery-20261123.md` | 超过 30 秒的回复转后台继续等并补发；分条间隔按长度；群里有人插话后引用原消息 |

## 验证读数

- 全档 `uv run python scripts/verify_tree.py` → **VERIFY_TREE_OK 25 gate(s)**、
  退出码 0（1194.1s，`output/verify-tree-full-20261108-record-final.log`）；
  11 道门 + 14 条旅程全绿，内含全量 pytest **4530 passed / 10 skipped /
  0 failed**（862.00s）。
- `verify_tree.py --structure` → 9 道结构门全绿，含第 11 道门的
  `ONEBOT_CHANNEL_E2E_OK`。
- `uv run python scripts/verify_onebot_channel.py` →
  `ONEBOT_CHANNEL_E2E_OK`（四段旅程：`send_private_msg` →
  `get_login_info` → `send_group_msg` → 群过滤负对照 → 语音段回复）。
- `uv run python scripts/check_onebot_bridge.py` → 本机当前报
  `ONEBOT_BRIDGE_CHECK_FAILED 4 problem(s)`：缺 sora 条目、端口无监听、
  WS 路由不可达、本机未配置 `SORA_ONEBOT_TOKEN`。
- `perf_all.py --quick` → PERF_ALL_OK；shell lint/build、ruff、doc_claims、
  进度索引 407 行双向门全绿。

## 剩余项与所需条件

- **外部条件**：真实 QQ 账号端到端需要运行中的 SnowLuma 实例并登录。
  本机 `onebot.json` 尚未添加指向 Core 的 `sora` 条目，
  `SORA_ONEBOT_TOKEN` 也未配置；自检脚本会逐项点名。
- **一手资料**：image 段的 https / loopback http URL、`base64://` 内联字节、
  缓存键补取与失效直链重试均已接通（P-416）。
- **产品语义**：富媒体出站已接通（P-415）。助手回复带媒体资产时，
  OneBot 的 message 是文本段加媒体段的数组，字节从对象仓读回并编码成
  `base64://`；读不到字节的引用跳过并计数，文本照常发。图片出站的真实
  QQ 端到端仍需运行中的 SnowLuma 实例并登录。
- **已接的边界**：视频/文件段只有存储路；缓存键语音段经 `get_record`
  转成 WAV 后交给 ASR，URL 语音段按原字节交给 Provider；群目标由
  `SORA_ONEBOT_PROACTIVE_GROUP_ID` 显式配置，Core 不从群事件里猜目标。
- **许可**：SnowLuma 是源码可见非商业许可、二进制另有 EULA，本产品不
  分发它；非官方协议的账号风险由使用者判断。
