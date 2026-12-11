# QQ 群聊上下文：旁听进历史、引用、@ 别人与表情（2026-11-23）

承接 `onebot-owner-and-person-scope-20261123.md`（第一刀：身份与作用域）。

## 1. 缺的是什么

- **被 @ 时不知道前面在聊什么。** 群里没 @ 她的消息只进内存观众池，不进群会话历史；
  别人 @ 她问「你觉得呢？」，她手里没有上文。
- **消息段被丢掉。** `reply`（引用）、`at` 别人、`face` / `mface`（表情）全部忽略：
  「@小红 你看这个」进来只剩「你看这个」，像是在跟她说；别人引用她上一句追问，她不知道
  引的是哪句；一张表情包进来是空消息。
- **@全体成员当成在叫她。** 群公告每条她都回。
- **主人的作息被群话污染。** `rhythm`、`relationship.history` 的轮数、`last_user_message_at`
  （主动开口量沉默）、`previous_message_at`（缺席冷却）都按全表 `role='user'` 读，群里 @ 她
  与别人私聊她的回合都算成主人开口。

## 2. 这一片做了什么

### 2.1 旁听进历史

群里没叫到她、她也不接话的一句，经 `LocalChannelGateway.observe()` 写进这个群的会话：
`role='user'`、`status='complete'`、`turn_origin='group-observed'`，正文「名片：内容」，
图片/语音只记 `[图片]` / `[语音或文件]`。不开回合、不写证据与任何记忆。她下次被叫到时，
历史视图（最近 40 行 / 2000 token）里就有前面大家在聊什么。

每个群只留最近 `OBSERVED_LINES_KEEP = 200` 条旁听行，每进 `OBSERVED_PRUNE_EVERY = 50` 条
清一次（`ConversationStore.prune_lines`，按 rowid 截断，走 `idx_messages_conversation`）。

群会话现场（`session.context`）改成群聊口径：「你上次说完之后，群里又有 N 条别人的话。接叫到
你的那一条就行，前面的话当背景看」，不再说「对方连着发了 N 条还没等到回复」。

### 2.2 消息段

| 段 | 现在 |
|---|---|
| `reply` | 记被引用消息的 id；适配器从见过的消息里找原文，正文前加「（回复小红说的「…」）」/「（回复你说的「…」）」，找不到写「（回复了一条更早的消息）」 |
| `at` 她 | 与从前一样：`at_self`，不进正文 |
| `at` 别人 | 正文留「@名片」；段里没名字时先写「@QQ号」，适配器用见过的群名片替换 |
| `at` 全体 | **不再算叫她**，正文留「@全体成员」，按没叫到处理（旁听） |
| `face` | 「[表情]」 |
| `mface` | 用它的 `summary`（如「[狗头]」），没有时「[表情]」 |

**回复她说过的话 = 叫她**：没 @、但引用的是她发出的消息时，按 @ 处理（读数
`group_reply_answered`）。她发出的消息靠回包认：发送时记 `echo → 文本`，SnowLuma 回包带回
`data.message_id` 后登记成「她说的」。

见过的消息（2048）、群名片（4096）、待回包的发送（512）都只在内存里，有界；断线或重启后清空。

### 2.3 消息行标来源

`messages.turn_origin` 现在有四个非空值（`gateway/config.py` 的 `NOT_OWNER_ORIGINS`）：

| 值 | 含义 |
|---|---|
| `group-chatter` | 水群回合（已有） |
| `group-turn` | 群里叫到她的回合（新） |
| `person-turn` | 别人私聊她的回合（新） |
| `group-observed` | 旁听的一句（新） |

主人的消息行仍是 `NULL`。按「主人」读的查询都加了 `turn_origin IS NULL`：
`ConversationStore.previous_message_at` / `last_user_message_at`、`UserRhythm` 的窗口、
`relationship` 的「认识第几天 / 聊过几轮」。精力负荷（`energy`）算她自己的忙，只排除旁听行。

### 2.4 群会话路由

`gateway/store.py` 的 `route_key()` 决定一条消息落在哪个会话。群里每个人发消息时
`sender_id` 不同，按旧公式会算出不同的 `conversation_id`：旁听行写进小红的会话，
@ 她的那句写进小明的会话，模型读不到前文。群消息因此按群号归会话，sender 维度换成
`group:<群号>`。

前缀 `group:` 用来防撞：QQ 群号与 QQ 号是两套独立编号，数值可能相同。没有前缀时，群
`10001` 和 QQ 号 `10001` 的私聊会算出同一个路由，群里能读到那个人的私聊历史。私聊的
`sender_id` 与 `conversation_key` 相同，路由保持旧公式，老的私聊会话照旧续用。

副作用：

- 升级后旧的按人分开的群会话不再被续用，群聊历史从新会话重新开始。群长期记忆按
  `group:<群>` 作用域存，落在记忆库里，与会话 id 无关，不受影响。
- 升级前未完成的群 claim / `late_target` 行挂在旧 route_key 上。重启后适配器按新路由
  查不到原 claim，那些等待中的迟到回复会放弃；回复本身没有生成，QQ 那边收不到补发。

## 3. 文件

| 文件 | 改动 |
|---|---|
| `core/src/sora/gateway/config.py` | 三个新来源标记与 `NOT_OWNER_ORIGINS` |
| `core/src/sora/gateway/adapters/onebot_protocol.py` | `reply` / `at` 别人 / `at` 全体 / `face` / `mface`；`OneBotInbound.reply_to`、`mentions` |
| `core/src/sora/gateway/adapters/onebot_bot.py` | 见过的消息与群名片、她发出的消息回包登记；`_render_text`；回复她 = 叫她；`_observe_line`；读数 `group_lines_observed`、`group_reply_answered` |
| `core/src/sora/gateway/service.py` | `observe()` 与定期清理 |
| `core/src/sora/gateway/store.py` | `route_key()` 对 onebot 群消息按 `group:<群号>` 归会话：旁听行与 @ 她的回合写进同一个 `conversation_id`，与同号 QQ 私聊不撞；私聊路由不变 |
| `core/src/sora/application/conversation.py` | 两个「主人上次开口」查询只读 NULL 来源；`prune_lines` |
| `core/src/sora/runtime/runs.py` | `_row_origin`：非主人回合的消息行标 `group-turn` / `person-turn` |
| `core/src/sora/runtime/contributors.py` | `session_context` 的群聊口径 |
| `core/src/sora/presence/rhythm.py`、`presence/energy.py`、`cognition/relationship.py` | 只读主人的行（精力只排除旁听行） |
| `tests/test_onebot_channel.py` | 段解析；旁听进下一轮历史且不写主人台账；回复她当成叫她并带引用；@全体不叫她；两条旧断言随语义更新 |
| `tests/test_session_context.py` | 群聊口径；旁听行不算主人开口；清理只留最近 N 条 |
| `tests/test_gateway.py` | `test_onebot_group_route_is_per_group_and_namespaced`：同群不同成员同路由、群与同号 QQ 私聊不撞、私聊路由保持旧公式 |

**改了语义的旧断言**（不是修测试凑绿）：

- `test_group_events_report_whether_she_is_mentioned`：@全体 `at_self` 由真改假。
- `test_image_segments_become_bounded_urls`：正文由「看图」变成「看图[表情]」。

## 4. Verification

2026-11-24 在项目外的虚拟环境 `C:\sora-venv` 里执行（`UV_PROJECT_ENVIRONMENT=C:\sora-venv`）。

```
cd core
uv run pytest -c pytest.ini -q --tb=short -rfE <21 个门禁文件>
  -> 348 passed, 2 warnings in 165.71s
  （含 test_onebot_channel.py、test_session_context.py、test_audience_ingest.py、
    test_user_rhythm.py、test_relationship_history.py、test_energy_load.py、
    test_time_initiatives.py、test_gateway.py、test_group_chatter.py；
    test_perf_hotpaths.py 与 test_db_growth_budget.py 在全量测试里，读数见第三刀文档）

uv run pytest -c pytest.ini -q --tb=short -rfE <6 个结构门禁文件>
  -> 40 passed in 6.55s（含 test_architecture_layers.py、test_ddl_single_source.py）

uv run ruff check --no-cache src ../tests scripts ../scripts
  -> All checks passed!（在项目外对逐字节一致的源码副本执行）

uv run python scripts/doc_claims.py
  -> DOC_CLAIMS_OK

uv run python scripts/verify_onebot_channel.py
  -> ONEBOT_CHANNEL_E2E_OK

uv run pytest -c pytest.ini -q --tb=short -rfE（全量）
  -> 25 failed, 5393 passed, 115 skipped, 2 warnings, 3 errors in 1699.54s
  （三刀共用同一次全量；失败均属环境问题，详见第三刀 Verification 与
   output/gates/full-latest.log）
```

清理在 50000 行规模下的查询计划未单独量；`test_perf_hotpaths.py` / `test_db_growth_budget.py`
在全量套件里。真机操作未做。

## 5. 限制与未做

- 引用只认这条连接上**见过**的消息；更早的消息、重启前的消息写「（回复了一条更早的消息）」。
  没用 `get_msg` 去补取原文。
- 旁听行不进记忆库：群友在群里说过的事实只有被叫到的那几轮会记下。是否从旁听里抽取，留给后续
  决定（成本与噪声都要先量）。
- 群名片只从这条连接上见过的消息里学；段里既没名字、也没见过的人，正文仍是「@QQ号」。
- 历史数据不迁移：此前群 @ 回合的消息行仍是 `turn_origin = NULL`，会继续算进主人的作息与轮数。
- 主动开口发出的消息不登记回包，别人引用主动消息时她认不出是自己说的。
