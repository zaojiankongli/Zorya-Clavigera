---
feature: conversation-paging
status: 已实现并复测（P-193：对话可以往前翻——Core 游标 + 壳前插 + 面板「更早」入口）
updated: 2026-10-25
---

# P-193：对话可以往前翻

## 1. 缺的是什么

面板一直只在**最近一页**里：`core.snapshot` 与 `conversation.history` 都把 `messages` **整体替换**，
而刷新按钮只是**再取一次最新**。对话长了以后，更早的内容**没有任何途径**能到——不是显示问题，
是**读能力少了一半**（与 P-191 / P-192 同一家族）。

## 2. 这一片做了什么

- **Core**：`history(..., before_seq=)`——`0` 表示没有游标（行为不变），正数取它**之前**的行；
- **IPC**：`conversation.history {before_seq}` 透传；回复带 **`before: true`（只有翻页读带）**，所以不认这个键的
  老壳仍然按「替换」处理，语义不变；
- **壳**：`loadOlder()` 用面板里最旧的 `seq` 当游标，收到 `before:true` 的回复就**前插**；
  面板只在「Core 可能还有更早的」（上一页是整页）时显示「更早」按钮。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_conversation_paging.py -q
    4 passed          # 最新一页不变 / 游标往回走 / 翻页回复带 before 标记 / 壳前插且入口受控

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

## 4. 测试当场抓到的回归（重要）

`bounded_int(payload, "before_seq", default=0)` 把**缺少这个键**当成非法值。第一版无条件调用它，
于是**每一条普通 `conversation.history` 都变成了 error**——也就是「刷新对话」会坏掉。

新写的 `test_the_paging_reply_is_marked` 先断言普通读取的 `before is False`，因此**在它还没机会上线前**
就红了（探针打印出 `plain keys [code, message]`）。修法：只有 payload 里**真的带** `before_seq` 才校验。

**这条回归如果只测「翻页能翻」，是测不出来的。**

## 4b. 全量 pytest 又抓到一处（第二类回归）

`test_ipc_payload_bounds::test_conversation_history_zero_is_invalid_not_silent_100` 红了：它用一个
**只认 `history(cid, limit)`** 的替身，而我的处理器无条件多传了 `before_seq=`。

这条比第一条更值钱，因为它指出的是**契约**问题：**普通读取不该改变调用形状**。修法不是改测试替身，
而是让处理器**只在真的要翻页时**才传游标——老 store 或替身照旧能用。

## 5. 边界（这一片**没有**证明的）

- **浏览器里没跑过**：`chat-older` 需要「上一页装满 100 条」才出现，任何旅程都到不了；这一条只有静态门；
- **没有「跳到某条消息」**：P-192 的搜索结果还不能跳回现场（那是下一片）；『更早』只能一页一页往回；
- **没有虚拟滚动**：前插会让 DOM 变长，几百条以后的滚动性能没量；
- **`historyExhausted` 的判据是「本页返回少于整页」**：若 Core 恰好返回整页且真的到底，会多显示一次按钮
  （再点一次才消失）；
- 移动端与视觉没做；没有真机目视。