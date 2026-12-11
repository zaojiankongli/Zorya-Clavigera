# QQ 送达：迟到的回复、打字节奏、引用（2026-11-23）

承接 `onebot-owner-and-person-scope-20261123.md`（第一刀）与 `onebot-group-context-20261123.md`（第二刀）。

## 1. 缺的是什么

- **超过 30 秒的回复直接丢。** `OneBotAdapter._answer` 重放 `submit` 最多 30 秒；还是 202 就
  `return None`，之后没有任何补发。以下情况 QQ 那边都石沉大海：模型首字慢、她忙或在休息被
  停放（Core 侧 reply hold，休息时段能停一整夜）、同一会话前一轮还没跑完被网关排队。
- **分条间隔固定 1.2 秒。** 一个字的「嗯」和五十个字的一段等一样久。
- **群里回复从不引用。** 人一多，看不出她在回哪一句。

## 2. 这一片做了什么

### 2.1 迟到的回复

`_answer(..., pending_ok=True)` 到点还没结果时不再当失败，而是抛 `_ReplyPending(reason)`
（`running` / `retry` / `unavailable`）。`_dispatch` 接住后交给 `_start_late_delivery`：后台任务
隔一阵重放**同一个**请求（幂等，不另开回合），拿到回复就发。

| 参数 | 值 | 理由 |
|---|---|---|
| `LATE_REPLY_DEADLINE_S` | 12 小时 | 覆盖夜里休息被停放、第二天早上才回 |
| `LATE_POLL_START_S` → `LATE_POLL_MAX_S` | 2 秒起，每次 ×1.5，封顶 30 秒 | 一次重放是一条 claim 读；12 小时约 1500 次 |
| `LATE_REPLY_LIMIT` | 64 条同时等 | 超出计 `late_replies_dropped`，`last_error = late_reply_overflow` |
| `LATE_UNAVAILABLE_GRACE_S` | 5 分钟 | 停放的 claim 在补投回合**开始**时就被标成完成，回合跑完前读回复是 `reply_unavailable` |

- 等的期间平台重推同一条：`_late_keys` 挡住，不开第二个等待。
- 原来那条连接断了：换一条还连着的发（动作按 QQ 号 / 群号路由）；一条都没有就放弃并计数。
- 几条停放的消息被同一轮接走（`flush_deferred` 一批投递，每条 claim 都链到同一个 run）：每条都会
  等到同一段回复。`_already_sent` 按「会话 + 回复文本摘要」10 分钟内只发一次，计 `late_replies_deduped`。
- 读数：`late_replies_waiting`、`late_replies_sent`、`late_replies_dropped`、`late_replies_deduped`。

### 2.1b 跨重启

后台等待只在内存里，Core 一重启就没了。现在收件信息落在 claim 行上：

- `gateway_requests.late_target`（TEXT，JSON；`GatewayStore.ensure_schema` 按已有的 `reply_sent_at` /
  `text_hash` 同一做法加列，不进 ADR-04 迁移链）。内容：发给谁（`kind`、QQ 号、群号、消息 id、名字）、
  原请求（正文、说话人、附件引用，重放时幂等摘要逐字段一致）、`turn_origin` / `memory_scope`、截止时间。
  route_key 是哈希，反推不出 QQ 号，所以要另存。
- 写：转入后台等待时（`_late_bookkeeping("set")`）。清：发出（同时 `mark_reply_sent`）或放弃时。
  **关机取消不清**：这正是要跨过去的那一刻。
- 接：重启后第一条 SnowLuma 连接进来时 `_resume_late_deliveries()` 读
  `pending_late_targets()`（最早的在前，最多 64 条；比 12 小时更早的顺手清掉），按原截止时间接着等，
  读数 `late_replies_resumed`。
- 重放的是同一个请求：重启时还在跑的回合被 `GatewayStore.recover()` 标成 `interrupted`，重放得到 409，
  这条放弃（回复本来就没生成）；网关排队中的（`deferred`、无 `user_message_id`）由 `submit` 的
  `_redispatch_parked` 重新开回合，作用域用存下来的；Core 侧停放的（休息时段）由启动时的
  `flush_deferred` 答完，`deliver_by_user_message` 把 claim 标成完成，重放读到回复。
- 去重跨重启：`sibling_reply_sent()` 查同一个 run 的其它 claim 是否已经 `reply_sent_at`，
  与内存里 10 分钟窗口的判定叠加。
- 回复好了但一条连接都没有：不放弃，接着等到 SnowLuma 重连再发。发送失败：下一轮重试
  （多条气泡时第一条可能重复一次）。

隐私：`late_target` 存了 QQ 号与原话。原话本来就在 `messages` 里；QQ 号只在等待期间存在，发出或
放弃就清空，不进读数、日志与 IPC。

### 2.2 打字节奏

`typing_pause_s(text)`：后一条发出前停 `0.4 + 0.06 × 字数` 秒，夹在 0.8～3.5 秒之间，加 ±15%
由文本自己决定的抖动（可复现）。「嗯」0.8 秒，十五六个字约 1.4～1.5 秒，长段 3.5 秒。

第一条之前不加「读消息」的停顿：真实回合里模型首字本身就要一两秒，再加只会更慢。

### 2.3 引用

`reply_action(..., quote_id=)`：引用段放在消息数组最前，只挂在第一条上。什么时候引用
（`_should_quote`）：

- 迟到的回复：总是引用（隔了一阵，不引用对方不知道在回哪句）。
- 群里：叫她的那条之后又有人说话（`_group_latest` 记每个群最近见过的消息 id），就引用。
- 私聊、及时的回复：不引用。

读数 `quoted_replies`。

## 3. 文件

| 文件 | 改动 |
|---|---|
| `core/src/sora/gateway/adapters/onebot_bot.py` | `_ReplyPending`、`typing_pause_s`、`_start_late_delivery` / `_deliver_late`、`_should_quote`、`_already_sent`、`_send_reply`（原派发尾部抽出）；`_answer` 的 `timeout_s` / `pending_ok`；删 `BUBBLE_GAP_S`；跨重启：`_late_target`、`_resume_late_deliveries`、`_late_bookkeeping`、`_late_duplicate` |
| `core/src/sora/gateway/store.py` | `late_target` 列；`set_late_target`、`clear_late_target`、`pending_late_targets`、`sibling_reply_sent` |
| `core/src/sora/gateway/adapters/onebot_protocol.py` | `reply_action(quote_id=)` |
| `tests/test_onebot_channel.py` | 节奏随长度、引用段在最前、群里何时引用、迟到回复照样送达并引用且重推不重发、同一轮回复只发一次；重启后从库里接着等并清掉记录、过期记录被清 |
| `docs/compose/spec/qq-humanlike-outbound-20261117.md` | 注明固定间隔已被取代 |

## 4. Verification

2026-11-24 在项目外的虚拟环境 `C:\sora-venv` 里执行（`UV_PROJECT_ENVIRONMENT=C:\sora-venv`）。

```
cd core
uv run pytest -c pytest.ini -q --tb=short -rfE <21 个门禁文件>
  -> 348 passed, 2 warnings in 165.71s
  （含 test_onebot_channel.py、test_gateway.py、test_deferred_reply.py、
    test_reply_hold.py、test_reply_pacing.py）

uv run ruff check --no-cache src ../tests scripts ../scripts
  -> All checks passed!（在项目外对逐字节一致的源码副本执行）

uv run python scripts/verify_onebot_channel.py
  -> ONEBOT_CHANNEL_E2E_OK

uv run pytest -c pytest.ini -q --tb=short -rfE（全量）
  -> 25 failed, 5393 passed, 115 skipped, 2 warnings, 3 errors in 1699.54s
  （三刀共用同一次全量。失败与本次改动无关：21 项来自 core/.venv 被 ACL 挡住、
   2 项 test_game_agent 假引擎子进程连接重置、3 errors 与 1 项 sealed_boot 是 sqlcipher3 缺失。
   详见 output/gates/full-latest.log）
```

「三条气泡按序到达」与「群里插话变成带引用段的数组」两条关注点都随 21 个门禁文件通过而得到覆盖；
迟到的回复与引用段相关用例均通过。真机操作未做。

真机：在 QQ 上找她，趁她回复之前换别的号在群里插一句，看她的回复是否引用；把模型地址临时改成很慢的
（或在她休息时段私聊她），确认迟到的回复照样到达。

## 5. 限制与未做

- 重启时**正在跑**的回合不会被补上：`recover()` 把它标成 interrupted，没有回复可发，这条放弃。
  要补，得在重启后重新开那一回合，可能重复写一次用户回合，没做。
- 真机没验重启：需要在她夜里休息时私聊她，停掉 Core 再启动，第二天早上看回复是否到达。
- `pending_late_targets` 每次启动全表扫一次 `late_target IS NOT NULL`，没有建索引；`gateway_requests`
  量大时再补。
- 不是主人的回合（群、别人私聊）仍然不停放、不进文本窗口（见第一刀）：停放补投不带作用域。
  这一刀只保证「停放了的也能送到」，没有给非主人回合加停放。
- 她忙或在休息被停放时，桌面上有一行提示（「等一下，我看完这一段。」/「她这个点不在…」），
  QQ 上什么都不发。
- 停放的一条被**下一条消息的回合**顺手接走时（`_send` 把 deferred 行折进新回合），那条的 claim
  不会被标完成，它的后台等待会一直等到 12 小时后放弃。回复本身已经随下一条发出，不会丢字，
  只是多占一个等待名额。
- 主动开口发出的消息不参与引用与去重。
