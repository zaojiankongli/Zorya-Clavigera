---
feature: initiative-message-stamp
status: 已实现并复测（P-234：她先开口的那句话，也带 Core 的时间戳）
updated: 2026-10-26
---

# P-234：她先开口的那句话，也带 Core 的时间戳

## 1. 缺的是什么（一次偶发红被追到根）

P-57 让「一条消息的时间在刷新前后不变」，但**只覆盖了跑出来的回复**：`conversation.message` 事件带
`created_at`，气泡于是用行的时间。

**主动开口那条线漏了**：`initiative_speaker._write()` 发出的事件**没有 `created_at`**，于是活气泡用
**到达时间**、刷新后的历史用**行的时间**。两者**同一分钟内相等**，**跨分钟就不等**——这正是
`inner-space` 里那条「偶发红」：第一次跑红、紧接着重跑绿（P-233 的边界里记过它）。

## 2. 这一片做了什么

- `ConversationStore.insert_message(..., stamp=...)`：新增**出参**，把该行自己的 `created_at` 交给调用方；
- `initiative_speaker._write()`：拿这个戳，并把它放进 `conversation.message` 事件；
- **门** `test_initiative_message_stamp`：她说的一句里，事件里的 `created_at` **必须等于**该行在历史里的
  `created_at`——**两个界面读同一个时间**。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_initiative_message_stamp.py -q
    1 passed

    $ cd core && uv run pytest -c pytest.ini ../tests/test_initiative_message_stamp.py ../tests/test_initiative_speaker.py -q
    8 passed

**负对照**：把事件里的 `created_at` 删掉 → 门当场红（`AssertionError`：事件里没有 `created_at`）；恢复后 8 passed。

## 4. 边界（这一片**没有**证明的）

- **只修了主动开口这一条**：其它 `conversation.message` 发送点（`runs.py` 的若干处）**没有逐一核对**是否都带
  `created_at`；
- **没有在浏览器里复现再验证**：修的是「两个来源」这层，旅程那条断言仍然只是**比较分钟字符串**——
  它现在应当恒定成立，但本片**没有跑足够多次**来证明抖动消失；
- **`stamp` 是出参**（可变字典），不是返回值：调用方忘了传就静默拿不到戳；
- **时区**：两边都是 Core 的 UTC ISO 字符串，渲染层的本地化没有变；
- 移动端与视觉没做。