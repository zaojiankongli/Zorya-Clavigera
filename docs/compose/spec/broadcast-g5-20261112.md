# 播出控制（2026-11-12）

- 状态：**实现完成，验证见 §4、§6、§8 与 §10**。对应差距文档 G5 的四片：用 OBS 作
  播出引擎的播出控制、节目单驱动的播出推进、结构化事件触发的播出警报、叠图层字幕。
  音频路由的安装说明尚未做。
- 上游：`docs/plans/2026-11-12-neuro-gap-solutions.md`（G5）、
  `docs/compose/spec/programme-20261112.md`（节目单的分段种类）。

## 1. 为什么用 OBS

RTMP/WHIP 的握手、编码、重连、丢帧补偿都是别人的成熟工作。这一层只做一件事：让她
在 Core 里切换播出场景。直播软件自己负责把画面送到平台。

## 2. 三条纪律

**默认关。** 没有 `SORA_OBS_PASSWORD` 就不连。一个装了桌面陪伴的人不该因为装过这个
适配器就去连一个本机的播出软件。

**只连 loopback。** `SORA_OBS_URL` 指向 `10.x` 之类的地址时记 `non_loopback_url` 并
拒绝连接——播出软件的控制口令不该发到别的机器上。

**失败只降级。** OBS 没开、口令错、场景不存在，都只让「场景没切」这件事发生，不影响
她说话、记忆与回合。

## 3. 协议与场景映射

协议形状取 obs-websocket v5：一条 WebSocket 上收发 JSON，请求是 `op 6`，响应是 `op 7`。
**响应体在 `d` 里**（`{"op":7,"d":{"requestId":…,"requestStatus":…}}`），读顶层会让
每一次请求都配不上对。

分段种类到场景名的默认映射：

| 分段 | 场景 |
|---|---|
| `open` | 开场 |
| `talk` | 主段 |
| `respond` | 答疑 |
| `break` | 休息 |

`scene_for` 允许调用方给一份覆盖映射；没有映射的种类不切场景（返回 `no_scene_for_kind`）。
同一个场景重复切换是空操作——不重复发请求。

另外两个动作：`set_source_visible`（显隐叠图层/字幕源）与 `set_muted`（同步她的音频源
静音；本机扬声器不受影响，这是两件事）。

## 4. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_broadcast.py` → **23 passed**（2026-11-15 复核；原记录为 14，真实 OBS 那一轮修出的三个缺陷各补了回归用例）。
  覆盖：没有口令就不连、有口令可用、非 loopback 地址是可见错误、loopback 判定、
  场景映射声明与覆盖；连接后先探活、切场景只发一次请求、同一场景不重复发、休息段切
  自己的场景、未映射的种类不切、被拒绝的请求按结果返回而不抛、源显隐与静音的请求体
  逐字核对、未连接时的请求干净失败、状态里的场景与计数。
- 与本片相关的合跑（播出控制、CoreContext、分层、自动化诊断）→ **61 passed**。
- `uv run ruff check src ../tests` → `All checks passed!`。


## 6. 握手与播出推进

**握手。** obs-websocket v5 要求服务端先发 Hello（op 0），客户端回 Identify（op 1），
再等 Identified（op 2）。不完成这三步时服务端不处理任何请求——只发请求的实现在真实
OBS 上会一直超时。

认证走挑战应答：`sha256( base64( sha256(password + salt) ) + challenge )` 再 base64。
**口令本身不上线**，Identify 帧里只有这个证明。

**播出推进。** `application/broadcast_sync.py` 是节目单与 OBS 控制之间唯一的连接点：
节目单不知道 OBS 存在，OBS 控制不知道节目单存在。它挂在既有的生产者注册表上，
与感知周期驱动同一种形状（副作用型，不产出候选）。

| 判定 | 行为 |
|---|---|
| 控制器没连上 | 不调用，报 `not_connected` |
| 分段没变 | 不重复切场景，报 `unchanged` |
| 分段变了 | 切一次，成功才记下「已切过」 |
| 切换失败 | 报原因，**不记为已切过**——下一次仍然会重试 |
| 节目单读不到 | 报 `programme_unavailable`，不抛 |

验证：`../tests/test_broadcast_sync.py` → **7 passed**。覆盖：新分段切场景、同一分段
不重复切、跨段再切、断连时不调用、切换失败可重试、节目单坏掉不抛、状态里的
上一次分段与计数。播出控制合计 **26 passed**（当时读数；2026-11-15 复核为
23 + 7 = **30 passed**）。

### 6.1 复核（2026-11-15）

- 协议形状与代码一致：握手 op 0 / 1 / 2；请求 op 6；响应在 op 7 的 `d` 里
  （`capability/broadcast.py`：`hello.get("op") != 0`、`identified.get("op") == 2`、
  请求体 `"op": 6`、`_request` 从 `d` 取 `requestStatus`）。
- 认证串与 §6 的公式一致：`sha256( base64( sha256(password + salt) ) + challenge )`，
  Identify 帧只带证明，不带口令。
- 三种降级原因都在：`non_loopback_url`（配置解析时）、`no_scene_for_kind`
  （没有映射的种类）、`not_connected`（连接没建起来时请求干净失败）。
- 警报三常数与表格一致：`MAX_AGE_S = 20.0`、`ALERT_VISIBLE_S = 6.0`、`SEEN_LIMIT = 512`。
- 字幕：`shell/src/stream/subtitle.ts` 与 `shell/e2e/subtitle.test.mjs` 都在；
  `tests/test_stream_overlay.py` 里 `test_the_overlay_shows_her_current_sentence` 与
  `test_the_subtitle_judgement_behaviour_check` 两条门禁都在。


## 8. 播出警报

`application/broadcast_alerts.py` 把 G3 的结构化事件（订阅、打赏、关注、raid）变成
OBS 警报源的显隐。五条纪律：

| 纪律 | 做法 |
|---|---|
| 只处理新事件 | 按「平台 + 发送者 + 时刻 + 种类」去重，同一事件只触发一次 |
| 只处理新鲜的 | 超过 20 秒的事件记为已处理但不触发——启动时把历史全播一遍会让屏幕闪成一片 |
| 自己负责收尾 | 警报源显示 6 秒后由下一次 step 收起。OBS 不知道「这是一个警报」，等它自己消失等于永远不消失 |
| 失败不抛 | OBS 没开、源不存在，都只让「屏幕没有反应」发生 |
| 时间轴 | step 的 now 与池的 received_at 同一时间轴（单调时钟），装配层传 time.monotonic()；墙钟纪元秒混进来会把每条事件都当成历史 |

去重表有界（512 条，先进先出）。被拒绝的显示记为已处理，不每一拍重试同一条。

验证：`../tests/test_broadcast_alerts.py` → **12 passed**。覆盖：新事件显示警报源、
同一事件不重复触发、历史事件不触发但记为已处理、到期自动收起、断连时不调用、
被拒绝的显示只计一次失败、非事件消息不触发、去重表有界、源名必填、状态计数、
真实单调时钟的池配 `time.monotonic()` 触发、墙钟纪元秒在单调池上一条都看不见
（时间轴纪律见 `live-story-driver-20261116.md` §2）。


## 10. 叠图层字幕

直播软件抓的是那扇只有形象的窗，观众听得到声音却没有字。叠图层现在带一个字幕条。

判定抽成纯函数 `shell/src/stream/subtitle.ts`，可以脱离浏览器单独测：

| 判定 | 行为 |
|---|---|
| 只说最后一句 | 整段回复铺成字幕会占满半屏；观众需要的是「此刻在说什么」 |
| 说完了就撤 | 她停下之后字幕继续挂着，会让人以为她还在说。留 1.5 秒够看完最后一句 |
| 不猜 | 没有助手消息、或者已完成但没有时刻的旧消息，什么都不显示——空字幕比错的字幕好 |
| 有界 | 一行最多 60 字，超出截断加省略号 |

叠图层的结构约束不变：`test_the_component_renders_only_the_avatar` 仍然断言它不含
`ChatPane` / `composer` / `send-button`——字幕属于画面的一部分，聊天界面没有因此长出来。

验证：`node shell/e2e/subtitle.test.mjs` → `SUBTITLE_OK`。覆盖：空列表与只有用户消息时
不显示、流式中只说最后一句、结尾正好是标点时取上一句正文、单句无标点照样显示、超长
截断带省略号、说完留 1.5 秒后撤、已完成无时刻的不显示、最新助手消息优先。
`tests/test_stream_overlay.py` 新增两条把它接进门禁（钩子存在 + node 行为检查）。


## 12. 真实 OBS 读数（2026-11-12）

这一段记录对一台真实的 OBS Studio 32.2.2 做的连接与切换，与前面用假对端跑的单测互补。

**环境**：OBS 32.2.2（Steam 版），obs-websocket 是内置插件；WebSocket 服务器在
`工具 → WebSocket 服务器设置` 里启用，端口 4455，服务端认证开启。

**握手与认证**：`ObsController.connect()` 返回 `True`。Hello（op 0）→ Identify（op 1，
带挑战应答证明）→ Identified（op 2）全流程通过，`GetVersion` 请求成功。

**场景**：这台机器的 OBS 原本只有「场景」与「场景 2」两个场景，代码默认的四个名字
一个都不存在，切换被服务端拒绝（`No source was found by the name of 开场`）。按路二
建了四个场景，切换随即成功：

```text
open    -> ok=True scene=开场  实际=开场
talk    -> ok=True scene=主段  实际=主段
respond -> ok=True scene=答疑  实际=答疑
break   -> ok=True scene=休息  实际=休息
```

**Core 装配**：带 `SORA_OBS_PASSWORD` 启动真实 Core 之后，`autonomy.state` 的
`broadcast` 一节是
`{"configured": true, "usable": true, "connected": true, "requests": 1, "applied": 1}`；
OBS 自己的日志也记下了来自 `127.0.0.1` 的客户端连接并保持打开。

**播出推进**：用真实的 `ProgrammeRunner` 驱动真实的 `BroadcastSync`，对真实 OBS 切场景。
开场切到「开场」、六分钟后切到「主段」，之后分段没有变化时正确保持不动
（`reason=unchanged`，`controller` 的 `scene_changes` 停在 2）。

**真实连接抓出的三个缺陷**（假对端看不出来，都已修好并保留在实现里）：

| 缺陷 | 现象 | 修法 |
|---|---|---|
| `__anext__` 不存在 | 握手第一步抛 `AttributeError`：`websockets` 的客户端连接是异步可迭代对象，但本身没有 `__anext__` | 显式取一个帧迭代器，读取循环复用它 |
| 响应数据被丢掉 | `GetSceneList` 成功却拿不到任何场景：`_request` 只保留 `ok` 与 `error` | 保留 `responseData` 到 `data` |
| 控制器从不连接 | 装配里只有构造，没有 `connect()`，`connected` 永远为假 | 启动时建连、收尾时 `close()` |

## 13. 诚实清单

- **真实 OBS 已连上，但场景是空的**：四个分段的场景已经建好，切换也验证过，但它们
  里面没有任何源，切过去是一块黑屏。把形象放进画面需要给每个场景加一个浏览器源，
  指向叠图层那扇窗，那是布置工作。
- **音频路由只有说明没有实现**：她的声音同时到本机扬声器与推流混音，需要一条虚拟
  音频设备，那是安装配置，不在代码里。
- **字幕没有像素读数**：判定有真实 node 行为检查，但叠图层上的实际渲染没有截图对比
  （无头环境抓不到 Tauri 那扇窗）。
- **警报与播出推进只在自主心跳运行时推进**：两者都注册成了生产者，而生产者挂在自主
  心跳上。自主默认关，所以它们在没有打开自主时不会运行（实测 20 秒内 `checks` 为 0）。
- **警报不带文字**：只切换源的显隐，没有把「谁订阅了」写进 OBS 的文字源。那需要
  `SetInputSettings` 与一个文字源，另立项。
