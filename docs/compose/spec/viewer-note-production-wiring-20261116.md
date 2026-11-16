# 观众识别的生产接线（2026-11-16）

- 状态：**实现完成，验证见 §4**。上游：`viewer-memory-g7-20261112.md`（识别表与
  候选提权）、`gap-implementation-overview-20261112.md` §4 的未接清单。
- 本片把「来过几次、怎么称呼」接到真实的消息入口：三个聊天适配器共用同一条
  写入纪律，回头观众的缓存覆盖全部已接平台。

## 1. 登记表经网关暴露

`ctx.viewers` 是装配时后绑定的属性。`LocalChannelGateway.viewers` 是一个属性，
每次读取都拿当下 ctx 上的登记表；未装配时返回 None，适配器按「没有识别」处理，
一行都不写。做成属性：sealed boot 一类路径里网关与登记表的先后
并不固定。Twitch、OneBot、官方 QQ 三个适配器都经 `gateway.viewers` 读它。

## 2. 写入纪律：只有真的被接纳才记一次出现

「来过几次」说的是这个人出现过几次，与刷了几条无关。三个入口的接纳点：

| 入口 | 接纳点 | 挡在接纳之前的判定 |
|---|---|---|
| Twitch 弹幕 | 观众池判定 accepted | 池的长度、噪声、链接、去重、限速 |
| OneBot 私聊与 @ 到她的群消息 | `accepted_messages` 递增的那一刻 | 白名单、事件判重、媒体在途判重、形状校验 |
| OneBot 未 @ 的群消息 | 观众池判定 accepted | 池的全部判定 |
| 官方 QQ | 两层判重都通过、回合即将开始的那一刻 | 授权 openid、投递判重、文本校验、媒体在途、已答判重 |

写入是后台任务，失败只记日志——识别是加分项，不该影响收消息。收尾时等写识别
的任务全部完成：关闭之后还写一条会让计数比实际多。三个适配器同形。

**显示名**：OneBot 事件带对方自己填的名字，群名片优先于昵称
（`OneBotInbound.sender_name`）；Twitch 的昵称本身就是发送者标识；官方 QQ 的
事件不带昵称，留空——登记表不会用空名抹掉已知的名字。归一与 64 字上限由
登记表做。`sender_name` 只进识别表，不进状态读数与日志。

**隐私边界不变**：表里仍然只有平台、发送者、显示名、首见/最近时刻、计数。
接线测试逐列断言整行装不下那条消息的正文。官方 QQ 的 openid 进这张表与进
配对候选是同一类身份标识，且同样只在 `SORA_AUDIENCE_MEMORY` 明确打开时才写。

## 3. 回头观众缓存覆盖三个平台

`returning_pairs(viewers)`（`gateway/viewers.py`）按 `RETURNING_PLATFORMS =
("twitch", "onebot", "qq")` 逐平台读最近观众，读成 (平台, 发送者) 的集合。
一个平台读失败只影响那个平台；关着识别时是空集。装配层的
`_refresh_known_viewers` 用它填缓存，喂给池的候选判定。

缓存仍然只在装配时读一次（G7 切片 §6 的边界不变）：新观众要等下一次 Core
启动才被认成「回头的人」。

## 4. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_viewer_note_wiring.py` →
  **8 passed**。真网关、真观众池、真登记表、真 Core 回合（离线模型）：
  网关暴露登记表、私聊记下名字且整行装不下留言、重推不抬计数、未 @ 群消息
  只在池接纳时记（重复与短文本不记）、关着零写入、白名单拒绝零写入、
  收尾等写完、Twitch 经真网关记出现。
- `uv run pytest -q -c pyproject.toml ../tests/test_viewers.py` → **13 passed**
  （新增 3：缓存覆盖三平台、关着是空集、表被删掉时空手而归不掀翻调用方）。
- `uv run pytest -q -c pyproject.toml ../tests/test_qq_adapter.py` →
  **79 passed**（新增 3：接纳记出现且重推不抬、未授权零写入、关着零写入）。
- 受影响合跑（接线、登记表、提权、OneBot 通道、Twitch、网关、观众池、分层、
  CoreContext）→ **217 passed**。
- `uv run ruff check src ../tests` → All checks passed。
- 负对照两条：① 网关属性返回 None → 接线测试 **6 条红**（关着与白名单两条
  断言「零写入」的用例保持绿，它们不依赖写入发生）；② 绕过未 @ 群消息的
  入池判定 → 重复消息把计数抬到 2，用例红。恢复后全绿。

## 5. 诚实清单

- **缓存不刷新**：见 §3。新观众要等下一次 Core 启动才算「回头的人」。
- **没有「欢迎回来」的表达**：识别有了，用它的语料还没有。
- **没有保留策略**：这张表会一直长，「多久没来就忘掉」要与既有
  `retention_policies` 一起设计。
- **没有清理入口**：用户还不能删掉某条观众记录。
- **没有真实平台读数**：OneBot 只对本地 SnowLuma 形状的 WS 跑过，官方 QQ 只
  对本地假平台跑过，Twitch 只对脚本化行跑过；真实平台上的计数语义未量。
