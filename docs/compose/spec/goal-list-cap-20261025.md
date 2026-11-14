---
feature: goal-list-cap
status: 已实现并复测（P-182：「只显三条 + 等 N 件」两个分支都在真浏览器里证明了）
updated: 2026-10-25
---

# P-182：把「等 N 件」也送进浏览器

## 1. 缺的是什么

P-180 与 P-181 各留了同一句边界：**「等 N 件」在浏览器里没跑过**——旅程里做完的只有两件、放弃的只有一件，
三条以内不触发，那个分支只有静态门固定着。**一个只有静态门的分支，等于没有在真人用的那条路径上存在过。**

## 2. 这一片做了什么

在 `goal.e2e.mjs` 末尾加一段**批量造数据**的证明（都用协议，不点界面）：

- 造 **4 件**一步目标并各推进一步 → 它们变成「做完了」；连同旅程里已有的两件，共 6 件；
- 断言 `[data-testid="goal-completed"]` 里**恰好 3 个日期**，且文本里有 `等 N 件`；
- 再造 **3 件**并直接 `goal.status {status:"abandoned", reason:…}` → 连同已有的一件共 4 件；
- 断言 `[data-testid="goal-abandoned"]` 里**恰好 3 个日期**，且文本里有 `等 N 件`。

两条断言都盯**具体元素数量**（`.goal-done-day` 的数量），不是「文本里有 等 字」——这样「显了四条」也会红。

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_goal.py
    PASS 最近做完 caps at three and says how many more there are
    PASS 已放弃 caps at three and says how many more there are
    goal e2e passed 18 step(s) / GOAL_UI_E2E_OK      (16 -> 18)

    $ cd core && uv run pytest -c pytest.ini ../tests/test_goal_completed_line.py ../tests/test_goal_abandoned_line.py -q
    8 passed

**负对照**：把 `COMPLETED_SHOWN` 改成 99（等于不截断）→ 旅程当场红（等不到 `等 N 件`）；还原后 18 步绿。

## 4. 顺带把两处旧边界标注为「已补」

P-180 / P-181 的切片文档里那句「在浏览器里没跑过」现在**不成立了**。两份文档都加了指向本片的注记——
**保留原文**（那是当时的真实状态），只补一条「已被 P-182 补上」。

## 5. 边界（这一片**没有**证明的）

- **只证明了「三条 + 等 N 件」的**形状**：没有验证长标题换行、没有验证 20 件时那一行的高度；
- **没有滚动/展开**：`title` 悬停仍是唯一看全的方式，触屏依旧看不到全部；
- **批量造的 7 件目标留在那个数据目录里**：旅程的数据目录每次随机，不影响别人，但这些行会出现在该次
  旅程后续的截图里；
- 移动端与视觉没做；没有真机目视。