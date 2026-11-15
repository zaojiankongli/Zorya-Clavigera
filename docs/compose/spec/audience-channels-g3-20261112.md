# 直播弹幕接入与观众池规模（2026-11-12）

- 状态：**实现完成，验证见 §4 与 §5**。对应差距文档 G3 的三片：一个直播平台通道、
  池规模随节奏档、结构化事件分层。B 站通道与候选显著度排序尚未做。
- 上游：`docs/plans/2026-11-12-neuro-gap-solutions.md`（G3）、
  `docs/compose/spec/audience-pool-20261112.md`（R4a 的池与入站）、
  `docs/compose/spec/cadence-policies-20261112.md`（两档节奏）。

## 1. Twitch 弹幕通道

Twitch 的聊天走 IRC over TLS。只读不需要任何凭据：用一个匿名昵称
（`justinfan` 加随机数字）就能连。发言才需要 OAuth，而发言不走这条通道——
她的回应仍然从 Core 的回合路径出去。

| 项 | 做法 |
|---|---|
| 开关 | `SORA_TWITCH_CHANNEL` 填了才连。默认关：装了桌面陪伴的人不该因为装过适配器就连去别人的直播间 |
| 频道名 | 小写、去 `#`、只允许 `[a-z0-9_]`，最长 25。填错给可见错误，不去猜一个近似的名字 |
| 入池 | 每条消息进同一个观众池，`platform="twitch"`。不开回合、不写数据库 |
| PING | 回 PONG，否则服务端会断开 |
| 断线 | 退避重连：两秒翻倍到一分钟封顶。IRC 被服务端周期断开属于常态，按正常路径处理 |

适配器遵守网关的生命周期协议：`start()` / `close()` / `mark_unavailable()`。共享存储
没准备好时 `mark_unavailable` 让它不连——没有观众池可写，连上去只是空转。

## 2. 池规模随节奏档

`POOL_SHAPES` 声明两档：

| 档 | 容量 | 窗口 |
|---|---:|---:|
| companion | 200 | 120 秒 |
| stage | 2000 | 60 秒 |

直播面对的是几千人的弹幕，陪伴面对的是几个人的群聊：同一组数会让其中一边要么塞满
要么空着。未知档位退回陪伴档——与节奏策略同一条纪律。

网关构造时收到当前节奏档并据此建池，`app.py` 把 `speaker_cadence.name` 传进去。

## 3. 为什么先做 Twitch 不做 B 站

Twitch 的只读接口不需要凭据，所以整条链路（连接、解析、入池、退避）可以在没有
任何密钥的情况下被完整实现与验证；B 站的弹幕要用户凭据与开放平台接口，属于
同一形状的下一个适配器，但它的验证依赖真实凭据。先做能验完的那一个。

## 4. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_twitch_chat.py` → **22 passed**（2026-11-15 复核；
  原记录为 16，该文件后来有用例增加）。
  覆盖：默认关、频道名归一化、非法频道是可见错误、`PRIVMSG` 解析（含空正文与
  非消息行）、匿名昵称形状、退避增长与封顶；连接侧：消息真的进池（platform、
  sender、正文逐项核对）、NICK 与 JOIN 发出去、PING 回 PONG、噪声不进池、
  `mark_unavailable` 之后不连、`close` 幂等；池规模：stage 容量更大窗口更短、
  未知档位退回陪伴档、两档都声明过。
- 与本片相关的全部文件合跑（Twitch、观众池、入站、回答观众、网关、OneBot、
  分层、CoreContext）→ **184 passed**。

### 4.1 复核（2026-11-15）

- 池形状：`POOL_SHAPES` 为 companion `(POOL_SIZE, WINDOW_S)` = 200 / 120 秒、stage
  `(2000, 60.0)`；未知档位经 `pool_for_cadence` 退回 companion。
- 事件分层：`EVENT_KINDS` 恰为 `subscription` / `cheer` / `follow` / `raid`，未声明的种类
  记 `unknown_event`；事件基准分 `2.0 + …`，普通问题封顶 `1.0`，两者同一条时间衰减。
- Twitch 通道：匿名昵称 `justinfan{10000..99999}`；频道名 `[a-z0-9_]{1,25}`；
  退避 `min(60, 2 * 2**min(attempt, 5))`；`CAP REQ :twitch.tv/tags twitch.tv/commands`
  发在 JOIN 之前；`submysterygift` 与 `giftpaidupgrade` 都归并成 `subscription`。

- `uv run ruff check src ../tests` → `All checks passed!`。
- `uv run python scripts/acceptance_smoke.py` → **ACCEPT_SMOKE_OK**。


## 5. 结构化事件分层

订阅、打赏、关注、raid 与普通弹幕走同一个池，但优先级不同：事件是「这一分钟值得
说一句」的信号，弹幕只是「有人在说话」。

| 项 | 做法 |
|---|---|
| 种类 | `EVENT_KINDS` 封闭集合：`subscription` / `cheer` / `follow` / `raid`。没声明的名字以 `unknown_event` 拒绝 |
| 过滤 | 事件跳过长度与噪声判定：订阅提醒的正文短，且平台已经确认过它是真事 |
| 候选 | 事件基准分 2.0 起（弹幕上限是 1.0），所以事件优先；同类里仍然最新的优先 |
| 统计 | `stats()["events"]` 按种类给出最近的计数，`autonomy.status` 因此看得见分层 |

Twitch 侧要专门请求 `CAP REQ :twitch.tv/tags twitch.tv/commands`：不请求这两项时
服务端根本不送 `USERNOTICE`，事件永远不会到达。解析时按 `msg-id` 归并——`sub`、`resub`、
`subgift`、`submysterygift`、`giftpaidupgrade` 都算订阅。没有正文的事件给一句可读的
替代（「订阅了」「发起了 raid」），否则它进不了池。

验证：`../tests/test_audience_pool.py` 与 `../tests/test_twitch_chat.py` 各补一组。
池侧：短事件被接受、未声明的事件名被拒、事件压过问题、事件之间最新者胜、统计分层。
连接侧：`USERNOTICE` 解析（订阅、续订、赠礼都归并、raid 无正文仍有可读文字、未声明
的 msg-id 不算事件）、事件真的进池、`CAP REQ` 发出去了。

## 6. 诚实清单

- **没有接真实 Twitch**：测试用内存里的读写端驱动 `_serve`，没有对真实 IRC 服务
  发起过一次连接。真实连接的握手、服务端心跳节奏、限流响应都没有读数。
- **只读、不发言**：她的回应不走这条通道。往外发言要 OAuth 与另一套限流，
  属于壳侧或网关侧的发送路径。
- **只测单次服务循环**：`run()` 的重连外层由退避函数与真实连接共同决定，测试只
  验证退避函数的读数，没有验证「断线之后真的重连成功」。
- **B 站通道没做**：需要用户凭据与开放平台接口，形状相同但验证依赖真实密钥。
- **只有 Twitch 送事件**：OneBot 与 QQ 的入站还没有对应的结构化事件，那两个平台
  的池里只有普通消息。
- **候选排序只做了事件优先**：显著度（直接称呼、回头观众、情绪内容）与决策模型
  排序都还没有。`cheer` 与 `follow` 两种种类已声明，但还没有适配器会送它们。
