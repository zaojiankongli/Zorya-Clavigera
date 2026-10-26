---
feature: all-message-events-stamped
status: 已实现并复测（P-236：每一条消息事件都带 Core 的时间戳——缺口名单清零）
updated: 2026-10-26
---

# P-236：缺口名单清零

## 1. 缺的是什么

P-235 立了门并登记了 **3 条已知缺口**（`runs.py::_send` 里的用户消息回声、延迟回声、停放回声）：
它们发 `conversation.message` 时**不带 `created_at`**，于是活气泡用到达时间、刷新后的历史用行时间——
和 P-234 修掉的是同一个病。

## 2. 这一片做了什么

- **用户消息回声**：`_send` 的 `insert_message` 拿 `stamp` 出参，事件带 `created_at`；
- **延迟（deferred）回声**：同样拿戳；
- **停放（parked）回声**：同样拿戳；
- **缺口名单清空**：`KNOWN_GAPS` 变成 `{}`，门仍然守着「名单里每条都必须仍然存在」——现在它守着**零条**，
  也就是说**任何新的无戳发送点都会当场红**。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_conversation_message_stamp.py -q
    3 passed

    $ cd core && uv run pytest -c pytest.ini ../tests/test_chat_budget.py ../tests/test_conversation_paging.py ../tests/test_initiative_message_stamp.py ../tests/test_conversation_message_stamp.py ../tests/test_deferred_reply.py -q
    28 passed

**门替我做了一次决策**：修完两处后它报 `these gaps are fixed or moved`，逼我把名单里剩下的两条删掉——
**登记不是修，修完必须回来销账**。

## 4. 一次失败的尝试（记下来）

我本来还想顺手修 `test_chat_budget.py::test_cancelled_request_holds_reservation_as_unknown` 的顺序依赖红：
把固定的 `asyncio.sleep(0.2)` 换成「等账本出现 reservation」。结果是**它变成确定性失败**（读到 `reserved` 而不是
`unknown`）——因为那条断言要的是**第一个分片已经到达之后**再取消，而「账本有行」比那更早。换成「等出现 streaming
消息」也不对。**整段改动已 `git checkout` 还原**（该文件 7 passed）。

## 5. 边界（这一片**没有**证明的）

**那条顺序依赖红仍然存在**：`test_chat_budget` 全量里偶发红、单跑绿，本片**没有修它**，也没有解释它；
**没有验证浏览器里时间不变**（修的是数据一致性，渲染未验）；`conversation.delta` 等其它事件没有审计；
移动端与视觉没做。