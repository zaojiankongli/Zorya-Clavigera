# 连发消息不再丢：被取消回合的用户消息回到队列（2026-11-20）

## 1. 问题

对方在几秒内连发三条消息，只有最后一条得到回复，中间那条静默消失。

实测（Core 侧 WebSocket，间隔 0.9 秒）：

```
user  complete  今天好累啊
user  complete  工作一堆没做完
user  complete  晚上吃什么好呢
assistant cancelled   （空）
assistant complete   累成这样还研究菜单呢。
```

第一条消息写进了库、状态是 complete，但它的回合被第二条取消，于是再也没人回答它。

## 2. 原因

`RunController._send` 的「一个会话同一时刻只跑一个回合」：新回合先 `cancel(existing)`，
再起自己的回合。取消只终止旧回合的流，不会把旧回合已经落地的用户消息放回停放队列，
所以那条消息既不是 deferred（不会被下一个回合带上），也不是被回答的（回合已取消）。

## 3. 修法

`ConversationStore.reopen_user_messages(run_id)`：把被取消回合里 `role='user'` 且
`status='complete'` 的行改回 `deferred`，返回改动的 id。`_send` 在 `cancel(existing)`
之后立即调用它；下一个回合的 `pending = await self._store.deferred_messages(...)` 就会
把这条消息一起带进本轮提示词，并在 `mark_messages_delivered` 里与当前回合一起结算。

旧回合已经吐出过字就不重开：对方已经看见她在答了，再答一次是重复。判据是同一个 run 下
有没有非空的 assistant 行。

## 4. Verification

- `uv run pytest ../tests/test_deferred_reply.py -q`：18 passed（新增
  `test_a_superseded_message_is_not_dropped`：连发两条后，两条用户消息都挂在同一个
  回合上、状态都是 complete，没有 cancelled）。
- `uv run pytest ../tests/test_lock_reentrancy.py ../tests/test_deferred_reply.py
  ../tests/test_text_window.py ../tests/test_reply_pacing.py ../tests/test_conversation.py
  ../tests/test_active_run_protocol.py -q`：46 passed。
- 真机复测（间隔 0.9 秒连发三条）：三条用户消息全部挂在最后一个回合上，回复里同时
  接住了「累」与「晚饭」。

## 5. 限制

- 被取消回合如果已经吐过字，那条用户消息不会重开：那半句已经发出去了，再答一次是
  重复。这种情况下对方看到的是「她答到一半换了话题」。
- 重开的消息按停放队列的到达顺序排进本轮，提示词里带的是它的到达时间；对方不会看到
  它被重排过。
