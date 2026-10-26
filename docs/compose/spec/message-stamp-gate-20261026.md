---
feature: message-stamp-gate
status: 已实现并复测（P-235：每条消息事件都要带 Core 的时间戳——变成门）
updated: 2026-10-26
---

# P-235：每条消息事件都要带 Core 的时间戳

## 1. 缺的是什么

P-57 让「消息时间在刷新前后不变」，P-234 补上了**主动开口**那条线——但那次是**逐条修的**。
同一个缺陷族里还有别处没修，而且**谁写新的发送点谁就可能再漏一次**，没有任何东西会提醒。

## 2. 这一片做了什么

**审计**：用 AST 扫出全仓 **9 处** `emit*("conversation.message", {...})`，其中 **5 处不带 `created_at`**；

- `initiative_speaker.py::_write` ✓（P-234 已修）
- **`inner.py::_speak_the_line`** —— 她心里的那句话，**这一片修好**（拿 `stamp` 出参，事件带戳）
- **`runs.py::commit_external_exchange`** —— omni 通话的助手行，**这一片修好**
- **`runs.py::_emit_bubble_text`** —— 分气泡的首行，**这一片修好**
- **`runs.py::_send` × 3** —— 用户消息/延迟/停放的**回声**，**登记为已知缺口**（同一个修法，留到下一片）

**门** `tests/test_conversation_message_stamp.py`：

- 每处以**字面量字典**发送的 `conversation.message` **必须带 `created_at`**；
- 仍缺的登记在 `KNOWN_GAPS`（**文件::函数** + 理由，同一函数多处用 `#2`/`#3` 计数）；
- **名单里的每一条都必须仍然存在**——修好了或代码搬走了都会红一次，逼人回来更新账；
- 外加一条自检（能识别缺 `created_at` 的字面量）。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_conversation_message_stamp.py -q
    3 passed

    $ cd core && uv run pytest -c pytest.ini ../tests/test_conversation_message_stamp.py ../tests/test_initiative_message_stamp.py ../tests/test_inner_share_age_gate.py -q
    10 passed

**负对照**：把 `inner.py` 那行的 `created_at` 删掉 → 门当场红（`['inner.py::_speak_the_line']`）；还原后 10 passed。

## 4. 边界（这一片**没有**证明的）

- **三条用户消息回声仍是缺口**：它们是同一种修法，本片只登记、未修；
- **门只认字面量字典**：payload 先存进变量再发送的写法**扫不到**（当前没有这种写法，但没人拦着）；
- **没有验证「事件带戳」之后浏览器里真的不变**：这是修「一个事实一个来源」，不是修渲染；
- **没有审计非 `conversation.message` 的事件**（`conversation.delta` 等）；
- 移动端与视觉没做。