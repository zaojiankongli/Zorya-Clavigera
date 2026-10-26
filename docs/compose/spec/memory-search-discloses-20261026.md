---
feature: memory-search-discloses
status: 已实现并复测（P-217：被截断的记忆搜索，现在自己说清）
updated: 2026-10-26
---

# P-217：被截断的记忆搜索，现在自己说清

## 1. 缺的是什么

P-216 的账本里，`memory.search` 是**唯一一条人真的会碰到边界**的读：搜索默认 8 条封顶，而界面**什么也不说**。
更糟的是壳自己请求 `limit: 12`——**连「12」这个数都没有出处**，读的人不可能知道自己看到的是不是全部。

## 2. 这一片做了什么

- **Core**：搜索改成读 `limit + 1`，回 `more: bool` 与 `shown: n`——**「还有更多」是一个事实，不是猜测**；
- **壳**：搜索结果显示一行「**显示 N 条**」，有更多时补「**，还有更多匹配没列出**」；
- **账本**：`memory.search` 从 `CAPPED_UNDISCLOSED` **搬到新的 `HAS_MORE_FLAG`**（既不说总数也不假装知道，
  只回答「有没有更多」），并加了一条门：这个桶里的读**必须真的读 `limit + 1`**。

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_memory.py
    PASS a memory search says how many it is showing
    shell e2e passed 15 step(s)      (14 -> 15)

    $ cd core && uv run pytest -c pytest.ini ../tests/test_limited_reads_inventory.py -q
    6 passed          # 账本 6 条：HAS_TOTAL 1 / PAGED 1 / HAS_MORE_FLAG 1 / CAPPED_UNDISCLOSED 5

    $ cd core && uv run pytest -c pytest.ini ../tests/test_memory_retrieval.py ../tests/test_memory_encoding.py -q
    296 passed

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

**一处噪声是旅程自己抓出来的**：第一版断言挂在每一次搜索上，于是同一条 `PASS` 打印了 **12 次**
（26 步）。**一个事实只需要一步**——加了一次性开关后回到 15 步。

## 4. 边界（这一片**没有**证明的）

- **只回答「有没有更多」**：没有真总数（要数就得跑第二遍检索，本片没做）；
- **`more` 的判据是「取到第 limit+1 条」**：检索是**排序**而不是集合，所以「更多」= 还有下一条，不是「还有 N 条」；
- **`shown` 在 `memory.state` 里，但别处没用到**：只有搜索面板读它；
- **`limit: 12` 仍然是壳自己定的**：本片没有把它收到 Core 的默认值（8）上，也没有解释为什么是 12；
- **没有在浏览器里看到「还有更多」那一半**：旅程只证明「显示 N 条」出现；
- 移动端与视觉没做。