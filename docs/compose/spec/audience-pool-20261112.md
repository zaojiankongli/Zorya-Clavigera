# R4a：观众消息池与入站（2026-11-12）

- 状态：**实现完成，验证见 §4 与 §7**。R4 分两片：消息池与入站（§1–§5），
  回答观众（§7）。
- 上游：`docs/plans/2026-11-12-live-presence-plan.md`（R4）、
  `docs/spec/value-policy-v1.md`（隐私条款）、
  `docs/compose/spec/desktop-channel-gateway.md`。

## 1. 为什么是内存池

观众消息与「用户说的话」是两种东西。用户说的话会抽取事实、进断言库、变成记忆；
观众的话只在这个会话里存在，用来回答「现在值不值得回应一句」，随进程消失。

因此 `sora/gateway/audience.py` 没有表、没有迁移、没有保留策略：一个固定长度的
环，满了丢最旧的。这条边界有专门的门：`tests/test_audience_pool.py` 会读源码，
出现 `sqlite`、`create_engine`、`sqlalchemy`、`insert_evidence` 或 `assertion`
任何一个就红。

## 2. 入站

OneBot 群消息里没有提到她的那些，此前只计数然后丢弃。现在它们先过一遍池子：

```
onebot 群消息（未 @ 她）
  -> OneBotAdapter._dispatch
  -> gateway.audience.ingest(platform="onebot", room=会话键, sender=发送者, text=正文)
  -> 池子（有界、内存）
```

提到她的消息仍然走原来的回合路径，不进池子——那是「用户在说话」，不是观众。

## 3. 过滤与限速

| 规则 | 值 | 判定的理由 |
|---|---|---|
| 最短 | 2 字 | 「1」「？」这类回声没有信息 |
| 最长 | 200 字 | 进不了一句台词，还会挤满窗口 |
| 至少一个中文字、字母或数字 | — | 纯表情与纯标点 |
| 链接与引流词 | `http(s)://`、`www.`、`vx`、加微信、看主页 | 弹幕里最常见的一类噪声 |
| 同人同文 | 窗口内重复即丢 | 复读机 |
| 单发送者 | 60 秒内最多 6 条 | 刷屏的人不该占满候选窗口 |
| 容量 | 200 条 | 内存上限；满了丢最旧的并计数 |

每个判定都是一个封闭的字符串（`too_short` / `too_long` / `unreadable` /
`link` / `duplicate` / `sender_flood` / `accepted`），计数在 `stats()["counters"]`。

**窗口与容量是两件事**：窗口（120 秒）决定哪些消息还算「最近」、可以成为候选；
容量（200 条）决定内存占用。一条两小时前的消息仍在环里等待被挤掉，但它已经不是
候选。测试里各有一条断言。

候选只取问题：有问号，或含「吗 / 什么 / 怎么 / 为什么 / 是不是 / 能不能 / 多少 /
哪个」。这是规则不是分类器——判错的代价是多问一句或少问一句，不是记错事实。

## 4. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_audience_pool.py` →
  **16 passed**（2026-11-15 复核；原记录为 10，该文件后来有用例增加）。
  覆盖：正常问题被留下并能成为候选；四类噪声全部被拒且池子仍为空；
  同人同文去重；单发送者第 7 条被拒而换一个人仍能进；容量满时丢最旧的并计数；
  陈述不成为候选；最新问题优先；窗口外的消息不再是候选但仍在环里；非法构造当场
  抛 `ValueError`；源码里没有持久化入口。
- `uv run pytest -q -c pyproject.toml ../tests/test_audience_ingest.py` →
  **2 passed**。直接驱动 `OneBotAdapter._dispatch`：未提及的群消息进池子、不开回合
  （假网关的 `submit` 一旦被调用就 `AssertionError`）、噪声不进池子。
- 与网关与 OneBot 渠道测试合跑 →
  `test_audience_pool / test_audience_ingest / test_gateway / test_onebot_channel`
  **147 passed**（当时读数；池与入站两个文件单独复跑为 **18 passed**）。

### 4.1 复核（2026-11-15）

常量与判定逐条对上：最短 2、最长 200、窗口 120 秒、容量 200（`POOL_SIZE`）、单发送者 60 秒 6 条；
六个拒收理由（`too_short` / `too_long` / `unreadable` / `link` / `duplicate` / `sender_flood`）
与 `accepted` 都在 `counters` 里；`_LINK` 用单反斜杠（`www\.` 与 `\bvx\b` 能匹配常见写法）。
读面：`gateway.status()` 的 `audience` 只报数量与计数器（`held`/ `recent`/ `senders`/ `events`/
`counters`），`gateway/config.py` 的 `disabled_status()` 用同一个 `empty_status()`。
回答观众的开关只认 `SORA_AUDIENCE=answer` 一个取值。
- `uv run ruff check src/sora/gateway/audience.py src/sora/gateway/service.py
  src/sora/gateway/config.py src/sora/gateway/adapters/onebot_bot.py` →
  `All checks passed!`

## 5. 读面

`gateway.status()` 增加 `audience` 一节，只报数量与计数器，不报消息内容——内容
留在内存里，不经过 IPC、不进日志。`disabled_status()` 用同一个 `empty_status()`，
一个从没收到过观众消息的网关与一个空池子，键必须一样。

## 6. 代码审查

`audience.py` 走完一轮 `ocr scan`（session `66dd5e52`）：**1 条**，核验为真并修复。

`_LINK` 正则里的 `www\\.` 与 `\\bvx\\b` 写成了双重转义。在原始字符串里，`\\`
是「字面反斜杠」，于是这两个分支只会匹配形如 `www\X` 的文本，而不是常见的
`www.example.com` 与 `vx` 号码——两条最典型的引流噪声被静默放过。改成单反斜杠。

测试同步补强：噪声用例此前只覆盖 `https://`，现在同时断言裸域名与微信号，
这样一来任何一个分支写坏都会让测试变红。

## 7. 回答观众

`sora/application/audience_speaker.py` 把池子里的候选变成一次真正的回合：走
`runs.send`，与用户发一条消息是同一条链路，不另开表达通道。

**默认是关的。** `SORA_AUDIENCE=answer` 才打开。一个装了 QQ 群的桌面陪伴不该因为
装过适配器就开始对陌生人说话；打开它必须是一次明确的声明。`on`、`1`、`true`、
`stage` 都算没开，只有 `answer` 算开——开关是一个取值，不是一堆真值。

判定顺序固定：

| 判定 | 依据 |
|---|---|
| `run_in_flight` | `runs.has_active_run()`，一个回合在跑就不答 |
| `daily_cap` | 当天已答条数到上限（默认 120） |
| `too_soon` | 距上一次回答不足 `min_gap_s`（默认 20 秒） |
| `no_question` | 池子里没有问题 |
| `failed` | `runs.send` 没有给出 run id；连续三次失败后放弃该候选 |
| `answered` | 成功：取走候选、记账、重置间隔 |

**只有真的开出去了才取走候选。** 回答失败时问题留在池子里，下一轮重试；否则一次
网络抖动就让那个观众的问题永远消失。

`autonomy.status` 增加 `audience` 一节。`None` 表示这一项没开，与「开着但一条没答」
是两件事，读的人需要能分辨。

### 代码审查

`audience_speaker.py` 走完一轮 `ocr scan`（session `dd3f3cd4`）：**3 条**，全部
核验为真并修复。

1. **`tick_once` 的检查与执行没有互斥。** 两个并发调用能同时通过同样的前置检查，
   于是同一条问题被答两次、当天上限被击穿。整段判定放进 `asyncio.Lock`。
   回归用例：`test_two_concurrent_ticks_answer_only_once`，让第一个 `tick_once`
   卡在 answer 里，再并发发起第二个，断言结果只能是 `answered` 与 `no_question`
   各一个、且只回答了一次。
2. **`policy` 的默认值把「没传」解释成「开着」。** 与「打开必须是一次明确声明」
   直接矛盾：任何忘记传参的调用方都会开始对外回答。改成必填参数，构造即声明。
   回归用例：`test_a_speaker_cannot_be_built_without_declaring_a_policy`。
3. **失败的候选会以轮询节奏永远重试。** 一条坏问题每半秒重打一次回答链路。
   连续失败三次就放弃该候选并计数 `given_up`。
   回归用例：`test_a_broken_question_is_given_up_after_three_tries`。

验证：`uv run pytest -q -c pyproject.toml ../tests/test_audience_speaker.py` →
**13 passed**。覆盖：一个问题被答一次并从池子消失；回答失败时问题留在池子里；
回合在跑时什么都不做（假 answer 一旦被调用就断言失败）；两条之间隔开；当天上限；
没有问题不算错误；开关只认 `answer`；三种非法上限当场抛错。与池子、入站、节奏、
循环、自动化诊断合跑 **77 passed**。

## 8. 诚实清单

- **没有接真实平台**：入站只有 OneBot 群消息这一条；抖音、B 站、Twitch 的弹幕
  协议都没有适配器，也没有凭据。
- **候选还没有消费者**：`candidate()` 目前只在测试里被读。把它变成一次真正的
  主动开口要新增语料触发词与「说出观众问题」的表达方式，属于 R4b。
- **问题判定是线索表**：含「吗」的陈述句会被当问题，反问句会被漏掉。
- **没有真实流量读数**：200 条、120 秒、6 条/分钟都是声明值，没有在真实直播间里
  标定过。
