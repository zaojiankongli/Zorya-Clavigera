---
feature: thread-picker-discloses
status: 已实现并复测（P-233：线程选择器说清自己是一段，账本这一栏只剩一条）
updated: 2026-10-26
---

# P-233：线程选择器说清自己是一段

## 1. 缺的是什么

`conversation.list` 是 P-216 账本里**人真的会碰到**的那条：线程选择器最多列 20 个对话（壳自己定的
`SHELL_LIMITS.threads`），而**界面什么都不说**——第 21 个对话在界面上**根本不存在**。

## 2. 这一片做了什么

- **Core**：`conversation.list` 读 `limit + 1`，回 `more` 与 `shown`；
- **壳**：选择器下方一行「**显示 N 个对话**」，`more` 为真时「，更早的没列出」，否则「，**已经是最早的一个**」；
- **账本**：`conversation.list` 从 `CAPPED_UNDISCLOSED` 移到 `HAS_MORE_FLAG`（**4 条**），
  沉默读只剩 **1 条**（`metacog.claims`）；
- 旅程 `inner-space` 补一条：选择器出现且匹配「显示 N 个对话」。

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS  the thread picker says how many conversations it is showing
    INNER_SPACE_E2E_OK 45 step(s)     (44 -> 45)

    $ cd core && uv run pytest -c pytest.ini ../tests/test_limited_reads_inventory.py -q
    7 passed          # HAS_MORE_FLAG 4 条 / CAPPED_UNDISCLOSED 1 条

## 4. 一次**不是我造成的**红（记下来）

第一次跑旅程时，我的新断言**通过**了，但**后面**一条步骤红了：

    AssertionError: the time on a message must not change when the page reloads

紧接着重跑一次：`INNER_SPACE_E2E_OK 45 step(s)` **全绿**。也就是说这是一处**偶发**（比较「刷新前后同一条消息
的显示时间」），与本片无关，但**它真实存在**。这一轮没有修它，只记录：同一个断言在两次相邻运行里一次一过。

## 5. 边界（这一片**没有**证明的）**

- **「更早的没列出」那一半没有数据触发**：旅程里只有 3 个对话，`more` 为假；
- **还没有把上限也固定住**：`SHELL_LIMITS.threads = 20` 与 Core 的默认 20 是**两个数字**，本片没有让它们对齐；
- **没有翻页**：选择器只显示最新 20 个，不提供「更早的对话」入口；
- **上面那条偶发红没修**：只记录，未定位；
- 移动端与视觉没做。