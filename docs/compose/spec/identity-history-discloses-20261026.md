---
feature: identity-history-discloses
status: 已实现并复测（P-218：版本历史被截断时自己说清）
updated: 2026-10-26
---

# P-218：版本历史被截断时自己说清

## 1. 缺的是什么

P-216 的账本里还剩 `identity.history`：面板**本来就会说**「只显示了最近 20 版」，但它判断的依据是
**「列表长度等于上限」**——一个**猜测**。真实情况可能是「恰好 20 版、没有更早的」，那时它会**说谎**；
而 Core 也从未告诉过它「还有没有更多」。

## 2. 这一片做了什么

- **Core**：`identity.history` 读 `limit + 1`，回 `more: bool` 与 `shown: n`（与 P-217 同一形状）；
- **壳**：列表下方一律显示「**显示 N 版**」，`more` 为真时补「**，还有更早的没列出**」——
  **这句话现在是事实，不再是数出来的**；
- **账本**：`identity.history` 从 `CAPPED_UNDISCLOSED` 移到 `HAS_MORE_FLAG`（该桶现在 2 条：
  `memory.search` + `identity.history`），缺口从 5 条降到 **4 条**。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_limited_reads_inventory.py -q
    6 passed          # HAS_TOTAL 1 / PAGED 1 / HAS_MORE_FLAG 2 / CAPPED_UNDISCLOSED 4

    $ cd core && uv run pytest -c pytest.ini ../tests/test_identity_history_surface.py ../tests/test_identity_comparison_surface.py -q
    9 passed

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

## 4. 边界（这一片**没有**证明的）

- **没有浏览器证据**：旅程里的身份步骤（P-153 的回退）不检查这一行；本片只有静态门 + 单测；
- **旧的「只显示了最近 20 版」提示仍然在**：`identity-window-full` 用 `length >= identityLimit` 判断，
  与本片的新行**并存**——两条信息在恰好 20 版时会**互相矛盾**（一条说「还有更早的」，一条说没有）；
- **`more` 的判据仍是「取到第 limit+1 条」**：排序/去重都在 store 侧，本片没有验证去重后的语义；
- **`identityShowOlder` 会换成 100 条上限**：那时 `more` 的依据也换成 `limit+1`，但 100 之后仍无出路；
- 移动端与视觉没做。