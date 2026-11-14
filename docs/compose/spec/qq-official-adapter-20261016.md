---
feature: qq-official-adapter
status: in-progress
updated: 2026-10-16
baseline: 7d22e07
implementation-state: verified-full-suite; real-credentials acceptance pending
---

# QQ 官方机器人适配器（第一个真实平台适配器）

用户 2026-10-16 的原话：

> 核心功能目前只是一个小demo 你继续开发

追问后确认方向：**「其实微信还可以搁置一下 对我来说 主要还是qq吧。这是目前网关需要走的部分
qq走官方渠道。」** 并补了一句架构要求：

> 我们这种网关做的话 又不同于 hermes agent。因为 hermes 网关似乎不共享记忆。（可以进行
> 源码考查一下）而我们这个肯定是需要对多网关底层进行记忆共享，但是网关之间聊天记录显示
> 还是各自按照各自的来。这就是仿照人日常聊天 多软件 聊天记录不共享但是底层的记忆是共享的。

## 1. 现状读数与源码考查

### 1.1 用户要的架构**已经存在**，缺的是适配器

`docs/compose/spec/desktop-channel-gateway.md:59-64` 原文：

> This is one user's companion. All allowlisted sender IDs must represent that same
> owner across platforms; their long-term memory/persona/relationship are shared.
> **Conversation history is separated by route, but cognition is intentionally shared.**

即「聊天记录按 route 分开、底层记忆共享」正是本仓库网关的既有契约，不是要新建的架构。
缺的是 `gateway/service.py:76` 的 `"native_adapters": []`——**硬编码为空**，且
`sora/gateway/adapters/` 目录不存在。同文件（规格 §215-229）也写明平台适配器
「await the user's account/credential choices and separate authorization」——从没做过。

### 1.2 Hermes 源码考查（按用户要求）

读 `C:\Users\饶策\Desktop\Hermes-Agent专题\13-多平台网关Gateway.md`：

- 它的网关是常驻 daemon，按 `session_key`（`agent:<profile>:<platform>:<chat_type>:...`）
  在 `_agent_cache`（LRU，cap 128，idle TTL 1h）里查/建 `AIAgent`。
- **它 Q4 明确写**：「内置记忆通常属于 **profile**，而不是天然按 chat 分桶，**不能把它的
  作用域等同于 `session_key`**」。即 Hermes 的记忆也是**按 profile 共享**的，`session_key`
  只隔离会话历史/缓存项。
- 它 Q3：「网关和 CLI 共用同一套 `SessionDB`；但运行时 agent 实例是隔离的」。

**结论**：用户描述的模型与 Hermes 实际一致（共享的是记忆/profile，隔离的是会话历史），
也与本仓库既有契约一致。**本片不需要改记忆作用域**，只需要真正的平台适配器。

### 1.3 依赖：零新增

`docs/spec/companion-architecture-v2.md` §3.1 已声明采用 `httpx`（应用 HTTP）、
`websockets`（本地 API）。QQ 官方机器人是「WS 收事件 + REST 发消息」，两者都已可用，
**不新增运行依赖**（`tests/test_adr_packages.py` 会拦新增）。

## 2. 契约（本片冻结的接口）

### 2.1 分层与放置

`sora.gateway` 是 L2（domain）。适配器放 `sora/gateway/adapters/`，**不得**向上 import
（`tests/test_architecture_layers.py` 静态检查，函数内延迟 import 也算）：

```text
sora/gateway/adapters/__init__.py        导出 QqBotAdapter / QqBotConfig / 协议函数
sora/gateway/adapters/qq_protocol.py     纯编解码，零 IO，可完全离线测试
sora/gateway/adapters/qq_bot.py          传输层：取 token、连 WS、心跳、REST 发送
```

`qq_protocol.py` 是**纯函数模块**：不 import httpx/websockets、不读环境、不写盘。
所有 QQ 线上格式细节集中在这里，因此**协议细节写错时是改这一个文件**，不是重写。

### 2.2 连接方向：事件是推来的，所以适配器必须出站

现有网关是**被动 HTTP 入口**（bridge 来请求）。QQ 官方是**出站方向**：适配器主动连
QQ 的 WS 收事件、再用 REST 发回复。因此适配器**不经过本地 HTTP 监听器**，而是
**进程内直接调 `LocalChannelGateway.submit()`**：

- 免去 loopback token（密钥不进环境变量、不进 URL）；
- 直接复用既有的 claim/去重/并发上限/deferred 停车语义；
- 「记忆共享 + 历史按 route 隔离」由 `route_key(channel, account_id, sender_id,
  conversation_key)` 天然保证（§1.1）。

### 2.3 事件 → IncomingMessage 映射

| QQ 字段 | 映射 | 说明 |
|---|---|---|
| `t`（事件类型） | 决定 `conversation_key` 与发送端点 | 只处理 `C2C_MESSAGE_CREATE`（单聊）与 `GROUP_AT_MESSAGE_CREATE`（群 @） |
| `d.author.user_openid` | 单聊 `sender_id` | 群消息改用 `d.author.member_openid` |
| `d.id` | `message_id` | 平台稳定消息 id（幂等键） |
| `d.content` | `text` | 需去掉 `<@!bot>` 之类的 @ 前缀并 trim；空白则**丢弃**（网关要求非空） |
| 单聊：openid / 群：`d.group_openid` | `conversation_key` | 单聊按人、群按群，历史互不串 |

`channel` 固定 `"qq"`；`account_id` 取配置里的 `app_id`。

### 2.4 回复发送

- 单聊：`POST {api_base}/v2/users/{openid}/messages`，群：`.../v2/groups/{group_openid}/messages`
- body 至少含 `content` 与 `msg_id`（**被动回复**：引用收到的消息 id，官方限 5 分钟内且次数有限）
- **必须分片**：网关回执上限 16384 字符，而 QQ 单条消息有长度上限；`split_reply()` 按
  上限切分且**不切断代理对（surrogate pair）**——切在 UTF-16 边界会把 emoji 劈成乱码。

### 2.5 零配置不连接（沿用既有契约）

没有凭据 → 适配器不建立任何出站连接、`native_adapters` 里不出现 `qq`。
有凭据但鉴权/连接失败 → 状态诚实上报 `error`，**不假装已连接**。
凭据经既有的 DPAPI 路径加密写入（`config.encode_provider_secret`，与 Provider 密钥同一格式），
并加入 `core_process.rs` 的 `PROVIDER_ENV_ALLOWLIST`；**密钥不进日志、不进 IPC 载荷**。

### 2.6 状态上报

`gateway.status` 的 `native_adapters` 从 `[]` 变为按实际启用情况返回 `["qq"]`；
新增适配器态字段（连接态/最后错误/收到的消息数），**不含凭据、不含 openid 明文**。

## 3. 不做的边界

- **不做个人微信**：用户已同意搁置；个人微信无官方 API，hook 方案会封号，本片不碰。
- **不做群聊全员回复**：只回 @ 机器人的群消息（避免在群里刷屏）。
- **入站图片**已接（`qq-inbound-media-20261103.md`）：事件里的 `attachments`
  取回字节、落进对象仓、随消息带给 Core；出站仍是纯文本，语音与文件入站未做。
- **不做主动推送**：QQ 官方主动消息需审核配额；本片只做被动回复。
- **不新增运行依赖、不新增表**：路由与请求复用 `gateway_routes` / `gateway_requests`。

## 4. 官方文档核对（2026-10-16 已做）

写入本片时**无法联网核对官方文档**（本机 web search 端点 401），所以初版常量取自模型知识。
随后用户提供了官方文档链接（`https://bot.q.qq.com/wiki/`），Lead 已抓取并**逐条核对**六页
（`access-token`、`event-emit/websocket`、`event-emit/payload`、`message/overview`、
`autogen/api/v2_users_user_openid_messages.post`、`openapi/wss/url_get`）。

### 4.1 核对结果：多数常量正确

| 本片常量 | 官方文档 | 结论 |
|---|---|---|
| `Authorization: QQBot {token}` | 「格式值：`QQBot ACCESS_TOKEN`」 | ✅ 正确 |
| 鉴权前缀 `QQBot` 用于 `/gateway` 与发送 | 官方示例一致 | ✅ 正确 |
| `INTENTS_DEFAULT = 1 << 25` | `GROUP_AND_C2C_EVENT (1 << 25)`，含 `C2C_MESSAGE_CREATE` 与 `GROUP_AT_MESSAGE_CREATE` | ✅ 正确 |
| 事件名两个 | 同名 | ✅ 正确 |
| `/v2/users/{openid}/messages`、`/v2/groups/{group_openid}/messages` | 同名 | ✅ 正确 |
| opcode 表 0/1/2/6/7/9/10/11 | 完全一致 | ✅ 正确 |
| Hello 的 `d.heartbeat_interval`（毫秒） | 一致（示例 45000） | ✅ 正确 |
| 心跳 `d` = 上次收到的 `s`，首次为 `null` | 一致 | ✅ 正确 |
| 被动回复 `msg_id` + 递增 `msg_seq` | 「相同 `msg_id + msg_seq` 重复发送会失败，可递增 `msg_seq`」 | ✅ 正确 |
| `GET /gateway` 取 WS 地址 | 一致（返回 `wss://api.bot.qq.com/websocket/`） | ✅ 正确 |

### 4.2 核对抓出的 5 处实质错误（均已修，见 §6.5）

1. **token 是独立主机**：官方 `POST https://api.bot.qq.com/app/getAppAccessToken`，与业务
   OpenAPI（`api.sgroup.qq.com` / 沙箱 `sandbox.api.sgroup.qq.com`）**不同主机**。初版把
   相对 `TOKEN_PATH` 拼在 `api_base` 上 → 打到错主机。
2. **token 失败时 HTTP 仍为 200**：官方原文「业务错误通过响应体的 `code` 返回，即使调用失败，
   HTTP 返回码仍为 `200`…不要只依赖 HTTP 返回码」。初版只看状态码 → 鉴权失败被误报
   `token_malformed`。
3. **被动回复有次数上限**：单聊 **60 分钟内 4 次**、群聊 **5 分钟内 5 次**。初版按分片数无
   上限发送 → 长回复超限必失败。
4. **Identify 需要 `shard`**：官方 payload 含 `shard: [0,1]`（无需分片即此值）。
5. **发送体应显式带 `msg_type: 0`**（官方文本示例如此；另有错误码 `22006 消息类型与内容不匹配`）。

### 4.3 仍是推断、保持可配的部分

- **单条文本长度上限**：官方只在错误码里说 `40054007 / 40054018`「消息长度超限」，**未给
  明确字符数**。本片取保守值 1500（宁可多分片也不触发参数错误），保持为可配常量。
- **`SORA_QQ_TOKEN_BASE_URL`**：介绍页 §8.5 写 `https://bots.qq.com/app/getAppAccessToken`，
  而 access-token 页写 `https://api.bot.qq.com/app/getAppAccessToken`——**两页不一致**，
  所以做成可配，默认取后者。

### 4.4 真机验证（2026-10-16，用户提供真实凭据后）

用户提供了真实机器人凭据，Lead 用它做了一次**只读**真机验证（**不发任何消息**，
只调 token + `/gateway` + WS 握手）。凭据只走进程环境变量，**从未写入**（验证后扫描
工作区与 `dist/`，无任何文件含该密钥；探针脚本已删）。

| 验证项 | 结果 | 意义 |
|---|---|---|
| `POST https://api.bot.qq.com/app/getAppAccessToken` | **200**，`access_token`（79 字符）、`expires_in: 7200` | 修正 #1（token 独立主机）**真机正确** |
| `POST https://api.sgroup.qq.com/app/getAppAccessToken`（**修正前的错主机**） | **404** | 修正 #1 的因果链闭合：不修就是死在这一步 |
| `GET /gateway`（沙箱 + 正式） | 均 200，返回 WS 地址 | opcode/端点正确 |
| WS 首帧 | `op=10` Hello，`heartbeat_interval=41250` | Hello 解析与「毫秒」语义正确 |
| `op=2` identify：`intents=1<<25`、`shard=[0,1]` | **被接受 → 收到 `op=0` `t=READY`**，回显 `shard=[0,1]` | intents 值、事件位、identify 形状**真机正确** |
| 心跳 `op=1`（`d`=上次 `s`） | 收到 `op=11` Heartbeat ACK | 心跳形状正确 |
| **`QqBotAdapter` 真连沙箱** | **`state="connected"`**、`last_error=None`、`api_base=sandbox`、`token_base=api.bot.qq.com` | **适配器本身在真机可用**（不只是常量对） |
| 密钥是否进状态载荷 | `secret in status == False` | R12 在真机路径上也成立 |

**这次验证仍然不是「QQ 已接通」**：上面全是**握手与鉴权**，**没有**收发过任何消息
（没有绑定沙箱用户、没有验证事件推送与回复链路）。要完成验收，用户还需在开放平台
配置沙箱（私信/群）并发一条真实消息走完整链路。

**安全事件（必须记录）**：用户把 AppSecret **直接贴进了会话**，因此该密钥已按「已泄露」
处理——Lead 已请用户去开放平台**重置**。验证用的凭据只在单个进程的环境变量里存活过，
未写入任何文件、未进任何日志（本片代码路径本来就不打印密钥）。
- `真实 QQ 号收发`属于**未验收项**，必须由用户拿真凭据跑一次才能声称可用。
  本文不会把「链路测试通过」写成「QQ 已接通」。

## 5. R-list

| # | 要求 | 位置 |
|---|---|---|
| R1 | 纯编解码：WS 帧 opcode 解析/构造，未知 opcode 明确拒绝 | `tests/test_qq_protocol.py` |
| R2 | 心跳间隔来自 hello，`op=1` 带 `d=last_seq` | 同上 |
| R3 | identify 帧形状正确且**不回显密钥** | 同上 |
| R4 | 单聊/群聊事件 → IncomingMessage 映射正确（含 @ 前缀剥离） | 同上 |
| R5 | 空白内容/未知事件类型被丢弃，不产生空信封 | 同上 |
| R6 | 回复分片按上限且不切断代理对 | 同上 |
| R7 | 发送端点按单聊/群聊分流 | 同上 |
| R8 | 假 QQ 服务下：收到事件 → Core 真跑一轮 → 回复发回 | `tests/test_qq_adapter.py` |
| R9 | 同一 message_id 重放不重复开跑（幂等） | 同上 |
| R10 | 未授权 openid 被拒，不进入 Core | 同上 |
| R11 | 零凭据不连接；`native_adapters` 不含 qq | 同上 |
| R12 | 适配器状态**不含密钥/openid 明文** | 同上 |
| R13 | 与另一渠道共享 cognition、但会话历史不串 | 同上 |
| R14 | token 打到**独立主机**（非 `api_base`），可用 `SORA_QQ_TOKEN_BASE_URL` 覆盖 | 同上（§4.2 第 1 条） |
| R15 | token 业务错误（HTTP 200 + `code`）**诚实上报**，不误报 malformed | 同上（§4.2 第 2 条） |
| R16 | 被动回复分片**按 kind 封顶**（c2c ≤ 4、group ≤ 5），超出截断并计数 | 同上（§4.2 第 3 条） |
| R23 | 被截断时**收信人看得见**（正文留痕），没丢就不许留痕 | `test_qq_protocol.py` + `test_qq_adapter.py`（§6.85） |
| R24 | 发送被平台拒收后，重推**必须**送达（不得被静默吞掉） | `test_a_rejected_send_does_not_mark_the_message_as_answered`（§6.84） |
| R25 | 重放已送达的回复仍**不得**重复气泡（R24 的对照） | `test_r9_a_replay_after_core_restart_does_not_duplicate_the_bubble`（§6.84） |
| R17 | identify 含 `shard: [0,1]` | 同上（§4.2 第 4 条） |
| R18 | 发送体含 `msg_type: 0` | 同上（§4.2 第 5 条） |
| R19 | 默认关配对：零名单时不连接、报 `no_authorized_senders`（既有行为不回退） | 同上（§6.7） |
| R20 | 开配对 + 零名单：可连接、`pairing=True`，但**陌生人仍不进 Core** | 同上 |
| R21 | 配对候选有界、去重，且**关闭配对时为空** | 同上 |
| R22 | 设置页可一键采纳候选（写名单 + **采纳即关窗**） | 同上 |

## 6. 实现记录

### 6.1 落地清单

| 件 | 位置 |
|---|---|
| 纯协议编解码 | `core/src/sora/gateway/adapters/qq_protocol.py` |
| 传输层 + 生命周期 | `core/src/sora/gateway/adapters/qq_bot.py` |
| 配置 | `core/src/sora/gateway/config.py`（`QqBotConfig.from_env`，凭据缺省即禁用） |
| 装配 | `core/src/sora/app.py`（随既有 gateway 一起 start/close） |
| 状态 | `core/src/sora/gateway/service.py` 的 `native_adapters` + 适配器态 |
| 设置页（状态） | `shell/src/components/ChannelsPanel.vue`（QQ 行显示真实适配器态） |
| 设置页（凭据） | `shell/src/components/ProviderConfig.vue`：AppID / AppSecret / 允许的发送者三个字段，走既有 `provider_config_set`（read-modify-write + DPAPI）；**留空即关闭**该渠道。没有这三个字段的话，适配器只能靠手改 `provider-env.json` 才能启用——「适配器存在」与「用户能打开它」会脱钩 |
| 设置页 fence | `tests/test_provider_env_file.py`：源码断言该表单真的写这三个键，且 `SORA_QQ_APP_SECRET` 命中密钥命名规则（DPAPI 加密）而 AppID/发送者不命中 |
| 假 QQ 服务 | `tests/qq_fake_server.py` 或测试内 fixture |
| 用例 | `tests/test_qq_protocol.py`、`tests/test_qq_adapter.py` |

### 6.2 Verification（2026-10-16 实跑；数字为按官方文档修正后的最终值）

| 门 | 命令（`core/` 下） | 读数 |
|---|---|---|
| 协议编解码 | `uv run python -m pytest -c pyproject.toml -q ../tests/test_qq_protocol.py` | **131 passed**（110 + §6.5 的 R14–R18） |
| 传输/装配 | `... ../tests/test_qq_adapter.py` | **67 passed**（含 §6.7 配对 12 条；连跑 3 次全绿） |
| 三者合并 | `... ../tests/test_qq_protocol.py ../tests/test_qq_adapter.py ../tests/test_gateway.py` | **253 passed** |
| 设置页 fence | `... ../tests/test_provider_env_file.py` | **9 passed**（含配对开关 fence） |
| 结构门 | `... ../tests/test_architecture_layers.py ../tests/test_adr_packages.py ../tests/test_ipc_dispatch.py` | **8 passed**（适配器留在 L2，无向上 import；无新依赖） |
| lint | `uv run ruff --version` → `ruff check src ../tests scripts ../scripts` | **0.16.8**（== `uv.lock`）；`All checks passed!` |
| 壳 | `uv run python scripts/shell_build.py` | `SHELL_BUILD_OK` |
| Rust | `cd shell/src-tauri && cargo test` | **19 passed / 2 failed**——2 条失败是 `provider_env_roundtrip_and_missing_file` 与 `secrets_are_encrypted_at_rest_and_roundtrip`，报 `create config dir failed: 拒绝访问 (os error 5)`，即本机 `%TEMP%` 不可写（本会话已确认的环境缺陷）。**已用 HEAD 对照证明 pre-existing**（换回 HEAD 版 `core_process.rs` 后同样这 2 条、同样 os error 5）。3 条 QQ/allowlist 用例（`qq_credentials_are_treated_as_secrets` 等）**全 ok**，证明 `[&str; 43]` 能被编译器接受 |
| 浏览器 e2e | `uv run python scripts/e2e_ui.py` | 9/9 PASS |
| 全量 | `uv run python -m pytest -c pyproject.toml -q` | **2694 passed / 9 skipped / 3 xfailed / 0 failed**（563.86s） |

**R8 的链路读数**（真实 `offline-v1` 模型、真 `httpx`/`websockets`、假 QQ 服务在
`127.0.0.1`；`submit()` **未被 mock**）：

```text
EVENT PUSHED        : {"t":"C2C_MESSAGE_CREATE","d":{"id":"qq-real-1",
                       "content":"在吗？","author":{"user_openid":"openid-owner"}}}
CORE MODEL CALLS    : 1                       ← 真跑一轮的证据
CORE user_text      : 在吗？
CORE reply sent back: {"kind":"c2c","target":"openid-owner",
                       "content":"早空在的，你说。","msg_id":"qq-real-1","msg_seq":1}
LOOPBACK LISTENER   : None disabled           ← 不经过 HTTP 监听器（§2.2）
NATIVE ADAPTERS     : ['qq']
SECRET IN STATUS    : False
```

**R13（用户要的语义）已双向固定**：同一 owner 在 `qq` 与 `wechat` 是两个 `route_key`
→ 两个 conversation，各自 history 只含自己的话；但 `cognition.search_active("咖啡")`
能取到 QQ 回合写入的事实，且 wechat 回合的模型 history 不含 QQ 那条。
用例：`test_r13_cognition_is_shared_but_history_stays_per_route`、
`test_r13_two_qq_conversations_do_not_share_a_transcript`。

**确定性**：`test_qq_adapter.py` 连跑 5 轮 ×5 次，每轮全绿（首轮 R8 有过一次与
「fake 先记账、适配器后计数」的竞态，已改为等待式断言）。加上 §6.4 的两条回归后该文件
为 **40 passed**。

### 6.4 独立验证抓到并修掉的一处真缺陷（2026-10-16）

**畸形 `SORA_QQ_API_BASE` 会让 Core 启动直接崩溃**（本轮引入，非 pre-existing）：
`_qq_valid_api_base` 的 `urlsplit(value)` 落在自己的 `try/except` **之外**，只有
`parts.hostname` 那一行被包住。畸形方括号 netloc（`http://[::1].evil.com`、
`http://[::1]evil.com`、`http://[::1`、`http://[]`、`http://[zzzz]`、
`https://[::1].evil.com`）会抛 `ValueError: Invalid IPv6 URL`，逃出 `QqBotConfig.from_env`；
而该调用在 **Core 启动期**（`app.py`），没有任何兜底，于是进程带 traceback 退出码 1 ——
**用户通过设置页写错一个基址，下次启动应用就起不来**，正好与本文档承诺的
「配置非法 → fail-closed → 上报 error」相反。

修法：把解析本身纳入 `try`（`except ValueError: return False`），并在 docstring 写明
「为什么必须在解析处兜底」。回归用例两条：
`test_a_malformed_api_base_is_an_error_not_a_startup_crash`（6 条参数化，全部须
`error="invalid_api_base"` 且不抛）与 `test_a_legitimate_ipv6_api_base_still_connects`
（防「修崩溃时顺手把合法 IPv6 全拒了」）。修后真实 Core 启动恢复打印 `SORA_CORE_READY`；
6 条畸形输入全部变成 `invalid_api_base`，合法 `http://[::1]:8080` /
`https://[2001:db8::1]` / `https://api.sgroup.qq.com` 未被误伤，host-confusion
（`http://127.0.0.1.evil.com`）仍被拒。

**另外两点由验证者披露、本片未修（如实记录）**：
① `QqBotConfig` 的校验只在 `from_env`，直接构造 dataclass 可绕过该安全取舍——当前
产品路径只有 `app.py` 走 `from_env`，属纵深防御建议；
② `_delivered` 是**进程内**去重：跨重启 + 平台重推同一 `message_id` 时 Core 的 claim
会阻止重复开跑，但**可能重复发一次回复**（当前只有同进程重放的用例覆盖）。

### 6.5 按官方文档修正的 5 处（2026-10-16，核对见 §4.2）

| # | 改前（模型知识） | 改后（官方文档） |
|---|---|---|
| 1 | `TOKEN_PATH` 相对路径拼在 `api_base`（`api.sgroup.qq.com`）上 | 独立 token 基址（默认 `https://api.bot.qq.com`），可用 `SORA_QQ_TOKEN_BASE_URL` 覆盖 |
| 2 | 只看 HTTP 状态码判 token 成败 → 鉴权失败误报 `token_malformed` | HTTP 200 时按响应体 `code` 判业务错误；频率限制可重试、其余 `token_rejected`；`message` 不进日志 |
| 3 | 分片数无上限（长回复超限必失败） | 按 kind 封顶：c2c ≤ 4、group ≤ 5；超出**丢弃、计数**（`truncated_messages`）**并在正文里留痕**（`TRUNCATION_NOTICE`，见 §6.85） |
| 4 | identify 只发 `token` + `intents` | 补 `shard: [0, 1]` 与最小 `properties` |
| 5 | 发送体只发 `content`/`msg_id`/`msg_seq` | 显式带 `msg_type: 0` |

`SORA_QQ_TOKEN_BASE_URL` 已加入 Rust 白名单与期望表。

**修正后的 R8 链路读数**（真跑，`submit()` 未 mock；token 与业务走**两个不同主机**）：

```text
TOKEN HOST         : http://127.0.0.1:<p1> (requests: 1)
BUSINESS HOST      : http://127.0.0.1:<p2> (gateway reqs: 1)
TOKEN MISROUTES    : 0                    ← 假服务在业务基址挂了哨兵路由
CORE MODEL CALLS   : 1
IDENTIFY shard     : [0, 1]
SENT BODY          : {"msg_type":0,"msg_id":"qq-real-1","msg_seq":1,...}
ADAPTER COUNTERS   : accepted=1 sent=1 truncated=0
SECRET IN STATUS   : False
```

**假服务的负对照（防止修完之后"假绿"）**：`tests/qq_fake_server.py` 现在起**两个** HTTP
服务器，token 路由只挂在 token 基址、业务基址同路径挂哨兵。故意把 `token_base` 指回业务
基址以复现旧 bug，得到 `misrouted_token_requests=1` / `token_requests=0`，会话报
`token_rejected` —— 也就是说「token 打错主机」这个缺陷**不会再在集成测试里静默变绿**。

**一处已裁决的取舍（不是缺陷）**：`SORA_QQ_TOKEN_BASE_URL` 含 `TOKEN` 子串，因而命中
共享的密钥命名启发式（`is_provider_secret_name`），设置页写入时会被 DPAPI 包裹。Lead
实测**两种写入形式都能用**：明文 `"https://token.example"` 与 DPAPI 包裹形式都能被
`provider_env_file_settings()` 正确解出、适配器都 `enabled=True`。该键没有 UI 入口
（用户手改 `provider-env.json`），所以明文路径也必须通——**已实测通**。不改那条共享
启发式（为单个键放宽它会削弱它本来的用途），行为已固定在 Rust 断言里。

### 6.7 配对（openid 的鸡生蛋，2026-10-16）

**问题**（本片设计疏漏）：适配器要「先有允许名单才连接」，而用户自己的 openid 只有机器人
收到他**第一条消息**时才知道——但那一刻它因「未授权」被丢弃、日志里也故意不写 openid。
更早一步：零名单时 `enabled=False`，适配器**根本不连接**，连第一条消息都收不到。

**契约**（已实现）：
- `SORA_QQ_PAIRING` 是**显式开关、默认关**，且是「无名单不连接」的**唯一例外**；
- **只在零个已授权发送者时生效**；已有名单时该标志被忽略（不可能成为"谁都能进来"的旁路）；
- 开窗时**陌生人仍然不进 Core**：不 `submit()`、不落记忆、不建会话；只记进
  **有界（≤4）、去重、挤最旧**的候选表（内存，重启即清）；
- 候选只在 `gateway.status` 的 `adapters.qq.pairing_candidates` 里露出，且**仅当
  `pairing=true`** ——载荷只走 ADR-06 已鉴权 loopback WS，不进日志；**关闭时必须为空**；
- 设置页一键采纳：把候选写进 `SORA_QQ_ALLOWED_SENDERS` 并**在同一次写盘里清空
  `SORA_QQ_PAIRING`**（采纳即关窗），沿用既有 `provider_config_set`，**未新增 IPC 命令**。

**Lead 独立验证**（脱离测试文件，直接驱动适配器 + 查库）：陌生人发来一条消息后

```text
claims table exists : False   (适配器连 claim 表都没建 → 陌生人完全没进网关)
pairing window open : True
candidates          : ['openid-stranger-9']
stranger rejected   : 1
MODEL CALLS         : 0      messages rows      : 0
gateway_requests    : 0      conversations rows : 0
REST replies sent   : 0
STRANGER CONTAINED  : True
```

即「陌生人不污染她的记忆与历史」在**数据库层面**成立，不只是断言成立。
采纳后同一个人再发消息 → `model.calls == 1` 且回复发回，闭环打通。

**不做的边界**：不自动信任第一个来消息的人（必须用户点一下）；不做超时自动关窗；
候选不写磁盘（关掉的窗口不记得谁来过）；不做多候选批量采纳。

### 6.84 发送被拒后重放被静默吞掉：`completed` ≠ 气泡已送达（2026-10-17）

**问题**：`_send_reply` 的返回值没被用。平台拒收（429 等）之后 `_handle_event` 照样
`_remember(key)`，把这条消息记成「已经回过」。而 `_delivered` 正是压制同一条事件再次
投递的东西——于是 QQ 重推时被**静默吃掉**，用户永远收不到回复。

先复现（`test_a_rejected_send_does_not_mark_the_message_as_answered`）：

```text
AssertionError: expected 1 sends, saw 0: []
```

**修法（两层）**：

1. `_send_reply` 改为返回 `bool`（**至少一片发出去了**），全部失败时**不记**已回；
   关停与中途失败都走 `break` + 统一的 `return self.sent_messages > sent_before`——
   已经发出去的分片算这条回复发了，否则中途失败会**重发读者已经看过的那几片**。
2. `_answer` 改为返回 `(回复文本, 是否重复)`，`duplicate` 由 Core 的 wire 给出。

**这一修暴露出一个更隐蔽的问题**：上一片修完之后 `_already_replied` 只认 claim 的
`completed`，于是**补发根本发生不了**——那次实现里 claim 就是 `completed`
（Core 的回合确实跑完了），而平台拒的是**发送**。两者必须分开：

```
completed          = Core 的回合跑完了
reply_sent_at 非空 = 气泡真的交到平台手上了
```

重放时只跳过**后者**。于是给 `gateway_requests` 加一列 `reply_sent_at`
（`GatewayStore.ensure_schema` 里 `ALTER TABLE` 原地升级，带 `PRAGMA table_info` 判重；
**不进迁移链、不动 ADR-04**，因为这张表归网关不归核心 schema）。
已验证**老库原地升级**：清掉列之后重跑 `ensure_schema()`，列会补上。

**两个坑，都由测试当场抓住**：

1. **不能拿 `completed` 当「已送达」**——那正是让补发失效的原因（见上）。
2. **测试与实现之间有竞态**：气泡对平台可见（`wait_for_sends` 返回）和 `reply_sent_at`
   写盘是两步。第一版测试在两步之间就"重启"了，于是断言的是**半完成的首次投递**，
   而不是重放行为，表现为「重放仍重复」。改成先等发送记录写入再重启。
   实现侧这个窗口是**有意的**：中间崩溃最多多发一次气泡，比丢消息好。

**不做的**：没有为「已消费 id 重放」改 Core 侧语义；没有让适配器自动重试发送
（那一轮的唯一机会就是平台的下一次重推）。

**验证**：`test_a_rejected_send_does_not_mark_the_message_as_answered`（拒收 → 重推必须送达）
与 `test_r9_a_replay_after_core_restart_does_not_duplicate_the_bubble`（重启重放不得重复）
**互为对照**，两者都必须绿。**MUT1**（去掉 `_record_sent`）只让后者转红（另 70 个不受影响），
证明写盘的发送记录对第三片的修复是**承重**的、不是装饰。



### 6.85 被截断的回复必须在正文里留痕（2026-10-17）

**问题**：长回复超过被动回复次数上限时，超出的分片被丢弃——但那只是**计数**。
计数在 Core 侧，收信人在 QQ 侧，他看到的是一句话**中途停住**，读起来像她说完了、
只是很短。她本人也永远不会知道自己少说了一截。

量级不小：网关回执上限 16384（`MAX_REPLY_CHARS`），而单聊被动回复只能装
4 × 1500 = 6000 个 UTF-16 码元。实测 `'partial:' + '字' * 15000` 会分成 11 片、
**丢掉 9008 个字**，而最后一片正好停在 1500/1500、没有任何标记。

**修法**：新增 `split_reply_capped(text, *, limit, max_parts, notice=TRUNCATION_NOTICE)`，
在 `split_reply` 之后按 `max_parts` 截断，并把说明塞进**最后一片的正文**：
内容缩到刚好装得下说明，而不是多切一片——多切的那一片会被平台按次数上限拒绝，等于没发。
丢弃数为 0 时逐字节等于 `split_reply(text)`，一个字都不动。

**两个实现坑，都由测试当场抓住（不是事后想到的）**：

1. **"把每片都缩窄以腾出空间"是错的。** 直觉做法是把每片缩到 `limit - notice`，
   但同一段内容（4 × 1500 码元）在 1490 的片宽下需要 **5 片**（`4 × 1490 < 4 × 1500`），
   平台会拒绝第 5 片 → 说明**永远发不出去**。正确做法是从**总容量**里扣掉说明的宽度
   （`room = max_parts * budget - notice_units`），少发几个字。
2. **预算必须按 UTF-16 码元算，不能按 Python 码点切。** 用 `text[:n]` 按码点截断，
   每个非 BMP 字符（emoji 是 1 个码点但 2 个码元）都会多算一格，于是又多出一片、
   说明再次被静默取消。emoji 用例是唯一在"合法但没留痕"这个状态下**静默通过**的，
   所以 `test_split_reply_capped_budgets_in_utf16_units_not_code_points` 专门固定它。

`notice` 恰好等于 `limit` 时它独占最后一片（正文用前 `max_parts - 1` 片）；
装不下则退化为只截断，绝不产生超过单条上限的分片。默认文案 `…（内容过长，后略）`
（20 个码元以内）用第三人称陈述事实，不冒充她说话的语气。

**验证**：`tests/test_qq_protocol.py` 新增 9 个（含 6 组参数化）固定"短回复逐字节不变 /
留痕只出现在最后一片 / 不超单条上限 / UTF-16 预算 / 分片数与代理对合法"；
`tests/test_qq_adapter.py` 新增"收信人看得见"与"没丢就不许留痕"正负对照。
两处变异各自验证：**M3** 把 `notice=""` → 只有 `test_a_truncated_reply_tells_the_reader_it_was_cut_off`
转红（另 69 个不受影响）；**M4** 把预算改回按码点切 → 只有 emoji 那条转红。
400 例随机 fuzz（`a`/`😀`/`中` 混合、1–30000 字、c2c 与 group）零违反合法不变量。

**闭环读数（2026-10-17，本机）**：全量 pytest **2745 passed / 9 skipped /
3 xfailed / 0 failed**（本次新增 17 个用例）；QQ 两个测试文件 **211 passed**；
ruff **All checks passed**；`doc_claims.py` **DOC_CLAIMS_OK**。
**仍未真机验证**：本片证明的是**分片与留痕逻辑**，不是真凭据下的观感——真机上
1500 这个数字本身仍是 §4.3 的可配推断，真发一条超长回复看对端实际接受多少，
仍需用户配好沙箱。

### 6.8 未做（明确不冒充）

- **完整端到端仍未验收**：真机验证只做到**握手与鉴权**（§4.4：token、`/gateway`、
  WS Hello、identify→READY、心跳 ack、`QqBotAdapter` 真连沙箱 `state=connected`），
  **从未收发过任何消息**（没绑沙箱用户、没验证事件推送与回复）。
  配对的真机闭环（真账号发第一条 → 桌面出现候选 → 采纳 → 真收到回复）也**还没走**。
  要走完它，用户需在开放平台配好沙箱（私信/群）并发一条真实消息。
- **两项仍是可配推断**：`GATEWAY_PATH`（官方以完整 URL 给出，本片存为路径常量）与
  `MAX_QQ_TEXT_CHARS = 1500`（官方只在错误码 `40054007/40054018` 说"长度超限"，无明确数字）。
- **微信**：用户已决定搁置。个人微信无官方 API，hook 有封号风险，本片不碰。
- **入站图片**已接（`qq-inbound-media-20261103.md`）；**语音与文件入站**、
  **主动推送**（QQ 官方主动消息需审核配额）仍未做。
- 群聊只回 @ 机器人的消息；`ChannelsPanel.vue` 的视觉效果只过了 `vue-tsc` +
  `vite build` + `e2e_ui`，**未经人眼确认**。
- ~~**采纳后不自动重启 Core**（只提示"重启后生效"）：`ChannelsPanel` 没有 `restart` prop，
  接上它要动 `App.vue`，不在本片写作用域。~~
  **已于 2026-10-17 关闭**：`App.vue` 传入 `:restart`，`adopt()` 写完配置后
  `await props.restart()`，文案改为"Core 已重启生效"。新增 `shell-qq-pairing-e2e`
  （真实 Core + 真实 WS + 真实浏览器）固定"采纳必然触发重启"，并已验证把 `adopt()` 回退成
  改动前形态会让该旅程变红。见 `qq-pairing-adopt-restart-20261017.md`。
- **配对候选只在内存**（Core 重启即清）：有意为之——写盘会需要新表，且会让"已关闭的窗口
  仍记得谁来过"。
- `perf_all.py` 完整步数、`cargo test` 全量未跑（cargo 已跑并证明 2 条失败是 `%TEMP%`
  环境缺陷、与 QQ 无关）。注：2026-10-17 新增 `shell-qq-pairing-e2e` 后目录为 **26 步**，
  `perf_all.py --component shell` 的 9 个成员已全绿。
