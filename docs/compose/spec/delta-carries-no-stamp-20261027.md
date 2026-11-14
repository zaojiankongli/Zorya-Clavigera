---
feature: delta-carries-no-stamp
status: 已实现并复测（P-276：片段不带时间，时间只有一个来源）
updated: 2026-10-27
---

# P-276：片段不带时间，时间只有一个来源

## 1. 先查（不是猜）

`conversation.delta` 的载荷是 `{run_id, conversation_id, message_id, seq, text, done}`——**没有 `created_at`**；
时间由收尾的 `conversation.message` 给出（`completed.message_created_at`）。这不是遗漏，是分工。

## 2. 这一片固定它

`tests/test_delta_carries_no_stamp.py`：扫描所有 `conversation.delta` 的 emit，**任何一条载荷里出现
`created_at` 就红**；另有一条自检（扫描必须真的扫到东西）。

为什么值得固定：如果哪天有人给片段加一个 `now()`，气泡上就会出现**两个时间**，刷新后不一致——
正是 P-234 修过的那类缺陷。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_delta_carries_no_stamp.py ../tests/test_conversation_message_stamp.py -q
    5 passed

    $ cd core && uv run ruff check ../tests/test_delta_carries_no_stamp.py
    All checks passed!

## 4. 边界

**只查字面量 payload**：如果将来有人用变量拼 payload，这条门看不见；**没有反向断言**「片段必须不渲染成气泡」；
**没有跑全量 pytest**；移动端与视觉没做。
