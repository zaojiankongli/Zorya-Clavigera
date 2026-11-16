# 观众识别（2026-11-12）

- 状态：**实现完成，验证见 §4、§6 与 §8**。对应差距文档 G7 的三片：观众识别、
  入站写入与候选提权、直播情节。三个适配器的生产接线与缓存的平台覆盖见
  `viewer-note-production-wiring-20261116.md`。
- 上游：`docs/plans/2026-11-12-neuro-gap-solutions.md`（G7）、
  `docs/compose/spec/audience-pool-20261112.md`（R4a 的内存池纪律）、
  `docs/spec/value-policy-v1.md`（隐私条款）。

## 1. 这一层刻意只回答一个问题

「这个人来过几次、怎么称呼」。它不记留言——观众说过的话留在内存池里随进程消失。
可复原性上的差别很实际：计数与显示名能让她说「欢迎回来」，而一条留言被存下来就等于
把一屋子路人的话变成了这个人的记录。

| 列 | 内容 |
|---|---|
| `platform` / `sender` | 平台与平台内的标识 |
| `display_name` | 对方自己填的名字，上限 64 字 |
| `first_seen_at` / `last_seen_at` | 第一次与最近一次出现 |
| `seen_count` | 来过几次 |

**没有任何一列能装下一条留言。** 这一点由结构断言守着，不停留在注释里的承诺：
`test_the_table_holds_no_message_text` 用 `PRAGMA table_info` 把列名逐字比对。

## 2. 默认关

`SORA_AUDIENCE_MEMORY` 明确打开才写。关着的时候 `note()` 直接返回 False，这张表
一行都不写——`test_a_disabled_registry_writes_nothing` 在写完之后直接数表里的行数。

一个装了群聊适配器的桌面陪伴不该因为装过适配器就开始记住陌生人。

## 3. 建表单源与 ADR

`ensure_audience_identity_tables(conn)` 是这张表唯一的 `CREATE TABLE`，迁移
`0065_audience_identity` 与 `ViewerRegistry.ensure_schema` 共用它（`tests/test_ddl_single_source.py`
会拦第二份声明）。表组登记进 `companion-architecture-v2.md` §5 的「（ADR 未预见）」
区（`tests/test_adr_tables.py` 双向核对）。

## 4. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_viewers.py` → **10 passed**。
  覆盖：默认关且只认明确取值、关着时零写入（直接数表里的行）、首次访问被计数、
  回头访问加计数且首见时刻不变、空显示名不抹掉已知的名字、显示名被截到上限、
  平台之间不共享身份、最近的观众在前、**表里没有任何一列能装下留言**、状态只说开没开。
- 与本片相关的全部文件合跑（观众识别、观众池、回答观众、Twitch、ADR 表组、建表
  单源、网关、分层、CoreContext）→ **128 passed**。
- `uv run ruff check src ../tests` → `All checks passed!`。
- `uv run python scripts/acceptance_smoke.py` → **ACCEPT_SMOKE_OK**。


## 6. 入站写入与候选提权

识别只有被「谁先被回应」用到才有意义，所以写入与提权一起做。

| 位置 | 做法 |
|---|---|
| 写入时机 | 只有**真的被接纳**才记一次出现：进观众池被接纳，或开回合被接纳。被去重、限速、白名单挡下的消息不让计数往上走——那个数说的是这个人出现过几次，与刷了几条无关。各入口的接纳点见 `viewer-note-production-wiring-20261116.md` §2 |
| 写库失败 | 只记日志。识别是加分项，不该影响收弹幕 |
| 收尾 | 关闭连接时等写识别的后台任务结束；关闭之后还写一条会让计数比实际多 |
| 提权幅度 | 候选分 +0.5。它压过新面孔（弹幕上限 1.0），但不越过结构化事件（基准 2.0） |
| 提权判定的形状 | 池的候选判定是同步的而查库是异步的，所以答案由装配层缓存后喂进去 |

缓存的那一步有个诚实的代价：装配时读一次，**之后不再刷新**。也就是说新观众要等到
下一次 Core 启动才会被当成「回头的人」。这个延迟可以接受——「欢迎回来」晚一天说，
与说错人的区别远大于这一天；而周期刷新要引入一个后台任务与它的寿命管理，属于
下一片。

验证：`uv run pytest -q -c pyproject.toml ../tests/test_viewer_weighting.py` →
**6 passed**。覆盖：进池的消息记下观众、被拒的噪声不记、关着识别时一次都不写、
回头的人压过新面孔（即使问题更旧）、没有识别时仍然最新者胜、回头的人不越过事件。


## 8. 直播情节

`application/live_story.py` 把一场直播里发生过的事写进**既有的** `episodes` 表：

| 入口 | 记什么 |
|---|---|
| `note_segment` | 这一轮进入了哪个分段（标题 + 这一段的目的） |
| `note_event` | 一件显著事件（第一次收到 raid、游戏胜利、唱完一首歌） |

三条纪律：

**走既有的经历表。** 经历表已经有证据链接、关闭状态与提示词消费点（`open_episodes`），
另起一张会让「她经历过什么」有两个来源。

**每条都带证据。** 写入之前先写一条 `evidence_events`（`source='live-story'`、
`kind='live_event'`），再把它的 id 作为引用。没有证据的经历是编出来的——这条纪律在
断言与反思上已经成立，在这里同样适用。证据写不进去时整条不写，不留无主的经历。

**同一件事只写一次。** 节目单每轮都会重新进入开场段，重复写会让经历表被同一句标题
灌满。幂等键是「轮次 + 分段」或「轮次 + 事件」；一轮里的事件另受 `MAX_EVENTS_PER_CYCLE`
上限——一个灌满经历表的轮次读起来与什么都没记一样。

只在 `SORA_CADENCE=stage` 下写：陪伴没有「一场直播」这个概念。`autonomy.status`
增加 `live_story` 一节报写入计数。

验证：`uv run pytest -q -c pyproject.toml ../tests/test_live_story.py` → **9 passed**。
覆盖：关着时零写入、分段变成带证据的经历、同一轮同一段只写一次、下一轮是新经历、
事件带种类、一轮事件数有上限、**每条经历都带证据**（直接查 `evidence_events` 与
`episode_evidence` 的行数）、证据写失败时不留经历、状态计数。

## 9. 诚实清单

- **缓存不刷新**：见 §6。新观众要等下一次 Core 启动才算「回头的人」。
- **没有「欢迎回来」的表达**：识别有了，用它的语料还没有。
- **情节的显著事件余下一类**：分段边界、raid 与唱完一首歌已写入
  （`live-story-driver-20261116.md`、`song-driver-and-lyric-events-20261116.md`）；
  「游戏胜利」等对局循环（`game-agent-20261112.md` 诚实清单）。订阅/打赏/关注
  是否入经历属内容判断，另立项。
- **没有保留策略**：这张表会一直长。它只有计数与显示名，量级可控，但「多久没来就忘掉」
  需要一条保留规则，与既有的 `retention_policies` 一起设计。
- **没有清理入口**：用户还不能删掉某条观众记录。
