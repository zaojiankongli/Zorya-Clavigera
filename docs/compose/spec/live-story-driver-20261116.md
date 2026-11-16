# 直播情节的驱动与警报的时间基准（2026-11-16）

- 状态：**实现完成，验证见 §4**。上游：`viewer-memory-g7-20261112.md` §8（情节的
  写入纪律）、`broadcast-g5-20261112.md` §8（警报）、`gap-implementation-overview-20261112.md`
  §4 的未接清单。
- 两件事同属「生产者真的在跑」这一类：情节的写入接上节目单与观众池；警报的
  推进修正时间基准。

## 1. 情节驱动：什么时候写

`application/live_story_driver.py` 的 `LiveStoryDriver` 每一拍做两件事：

| 写入 | 触发 | 幂等 |
|---|---|---|
| `note_segment` | 节目单当前分段（轮次 + 分段 id） | LiveStory 的轮次键：同一轮同一段只写一次 |
| `note_event`（kind=raid） | 观众池里新出现的 raid 事件 | 驱动按「平台+发送者+时刻+种类」去重；同一轮里 detail 固定为「收到 raid」，轮次键再挡一次 |

显著事件的种类是封闭集合 `NOTABLE_EVENT_KINDS = ("raid",)`：差距方案点名的
一类。订阅/打赏/关注是否入经历与「什么时候算一件值得记的事」是同一个内容
判断，另立项。「唱完一首歌」随歌曲驱动接入，「游戏胜利」随游戏代理接入。

装配：驱动在网关之后建（观众池住在网关里），只在 stage 节奏存在（陪伴档没有
节目单，驱动为 None）。`ctx.live_story_driver` 登记进 CoreContext 与 LATE_BOUND；
生产者 `live_story` 以 `requires=("live_story_driver",)` 注册，心跳经登记表解析。
写入计数经既有的 `autonomy.status` live_story 一节读出。

## 2. 两条时间轴不许混用

节目单按墙钟推进（`datetime`），观众池按单调时钟记 `received_at`。驱动读池
用 `pool.recent()` 不带 now——池用自己的时钟报最近事件；节目单的 now 只用于
分段判定与经历的时间戳。

警报同此纪律：`BroadcastAlerts.step` 的 now 必须与池的 `received_at` 同一时间轴。
装配层的生产者处理器传 `time.monotonic()`。墙钟纪元秒混进来时，纪元秒减单调秒
远超窗口，每条事件都被当成历史——警报看起来在、实际从不触发。

## 3. 警报的时间基准修正

`_run_broadcast_alerts` 传 `time.monotonic()`（心跳的 now 是墙钟，处理器里
`del now` 后取单调时刻）。`broadcast_alerts.py` 文件头写明这条时间基准；
守卫测试钉住装配层的传参形状。

## 4. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_live_story_driver.py` →
  **9 passed**。真实数据库 + 真实 EpisodeStore + 真实观众池（默认单调时钟）+
  FakeClock 节目单：分段变成带证据的经历（直接数 `evidence_events` 与
  `episode_evidence` 的行）、同轮同段只写一次、下一轮是新经历、池里的 raid
  变成经历、同一 raid 不记两次、同轮第二个 raid 仍是一条、非显著事件不记、
  关着零写入、生产者登记守卫。
- `uv run pytest -q -c pyproject.toml ../tests/test_broadcast_alerts.py` →
  **12 passed**（新增 2：真实单调时钟的池配 `time.monotonic()` 触发；墙钟
  纪元秒配单调池一条都看不见——钉住混用的形状）。
- `uv run pytest -q -c pyproject.toml ../tests/test_broadcast_wiring.py` →
  **3 passed**（警报守卫改钉 `alerts.step(now=time.monotonic())`）。
- 受影响合跑（情节驱动、情节、警报、播出守卫、CoreContext、分层、观众接线）
  → **48 passed**。`uv run ruff check src ../tests` → All checks passed。
- `uv run python scripts/acceptance_smoke.py` → **ACCEPT_SMOKE_OK**（真 Core
  装配带着新驱动启动）。
- 负对照两条：① 处理器改回 `now.timestamp()` → 播出守卫红；② 驱动读池传
  `now.timestamp()` → raid 经历缺失，用例红。恢复后全绿。

## 5. 诚实清单

- **只在自主心跳运行时写入**：驱动是生产者，挂在自主心跳上；自主默认关，
  关着时情节不写（与警报、播出推进同一条边界）。
- **显著事件只有 raid**：其余种类见 §1。
- **没有真实平台读数**：raid 只对脚本化入池跑过；真实 Twitch USERNOTICE 的
  计数语义未量。
- **缓存与保留**：观众识别侧的边界见 `viewer-note-production-wiring-20261116.md` §5。
