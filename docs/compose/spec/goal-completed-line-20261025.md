---
feature: goal-completed-line
status: 已实现并复测（P-180：「最近做完」有日期、只说三条）
updated: 2026-10-25
---

# P-180：「最近做完」要有日期，也要说清截断了

## 1. 缺的是什么

P-178 把做完的目标留在了卡片上，但那一行是**所有标题用「、」连起来**，且**没有日期**：

- 「最近做完」没有日期 = 「最近」不可读（要人自己记是哪天做完的）；
- 做完的事越积越多，这一行会**无限长**。

## 2. 这一片做了什么

- **日期**：每条后面跟 `（MM-DD）`，从 Core 每行都带的 `updated_at` 直接切（`slice(5, 10)`）——
  **不引日期库、也不用 `Date()`**，避免时区换算把日期挪一天；
- **只说三条**：最新的三条 + 「等 N 件」；整份列表放进 `title`（悬停可看全）；
- `goal-completed` 这个 testid 不变，既有旅程的定位不受影响。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_goal_completed_line.py -q
    4 passed          # 行类型带 updated_at / 每条有日期 / 只显三条并计数 / testid 不变

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

    $ cd core && uv run python scripts/e2e_goal.py
    goal e2e passed 16 step(s) / GOAL_UI_E2E_OK

**负对照**：把日期那个 `<span>` 去掉 → 旅程里新加的日期断言当场红（`the 最近做完 line has no date`）；
还原后 4 passed、旅程 16 步绿。

## 4. 过程中撞到的一件事（值得记）

第一版把这些 `const` 插进了 `submitAbandon()` **函数体**里（我用了一个函数内的锚点当作模块级位置），
于是模板里 `completedShown` / `completedMore` 全部「不存在」——`vue-tsc` 报 4 条 TS2551、`pnpm lint` 也是红的。
**构建当场拦住了**，没有跑到浏览器。这再次说明：模板里用到的名字必须是 **`<script setup>` 顶层**的。

## 5. 边界（这一片**没有**证明的）

- **「等 N 件」在浏览器里没跑过**：旅程里只有两件做完的事（三条以内不触发），这一条只有静态门；

> **P-182 已补**：用协议批量造了四件做完的事，浏览器里确认「只显三条 + 等 N 件」。
> 见 `goal-list-cap-20261025.md`。
- **没有「展开看全部」**：整份列表只在 `title` 悬停里，触屏看不到；
- **日期只到天**：`MM-DD` 不带年份，跨年时两条 12-31 / 01-01 会看起来像同一年；
- 移动端与视觉没做；没有真机目视。