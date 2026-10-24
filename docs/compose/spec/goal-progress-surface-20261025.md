---
feature: goal-progress-surface
status: 部分实现（P-176：Core 与卡片已加「第 N/M 步」；**浏览器证明未落地**，如实记）
updated: 2026-10-25
---

# P-176：目标卡片要说得出「走到第几步」

## 1. 缺的是什么

路线图一直记着一条缺口：**`goal_progress` / `goal_completed` 不可判定**——卡片只知道「在推进 / 已放一放」，
说不出「这四步走到第几步」。而这份数据一直都在 `goal_steps` 里，只是没有读面交出**两个数字**。

## 2. 这一片做了什么

- **Core**：`get_goal` 与 `list_goals` 各加 `steps_done` / `steps_total`。前者用已经载入的 steps 现算，
  后者用**一条分组 COUNT**（按列出的 id 批量），所以两个数字来自**同一次读**、不可能互相矛盾；
- **壳**：`GoalRow` 加两个可选字段；`GoalCard` 在**有计划的目标**上显示「第 N/M 步」；
- **不新增事件、不新增迁移**：`goal.state` 本来就在推进后推给壳。

三条纪律写在实现里：

- **没有计划的目标报 0/0，卡片不显示**——「没有计划」不是「0/0 完成」；
- 两个数字来自同一次读，不存在「读到一半变了」的中间态；
- 卡片只读不改：进度不是可写状态。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_goal_progress_surface.py -q
    4 passed          # 计数跟着计划走 / 无计划报 0-0 / 全部完成且目标 done / 卡片只在有计划时渲染

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

    $ cd core && uv run python scripts/e2e_goal.py
    goal e2e passed 12 step(s) / GOAL_UI_E2E_OK      # 既有旅程仍绿（本片没往它里面加断言）

**负对照**：把 `list_goals` 的 `steps_done` 硬写成 0 → `test_the_counts_follow_the_plan` 当场红
（「the list face must report the same numbers as the single read」）；还原后 4 passed。

## 4. 没做成的事：**浏览器证明**（如实记）

我试图在 `goal.e2e.mjs` 里加一条：用协议创建一个**带三步**的目标 → 断言卡片出现「第 0/3 步」→ 推进一次 →
断言变成「第 1/3 步」。**这条没有跑通**：

- 先按行定位（`[data-testid="goal-list"]` + `hasText` + 芯片）→ 超时；
- 再改成纯文本等待（`document.body.innerText.includes("第 0/3 步")`）→ 也超时；

也就是说在**那次旅程里**芯片确实没进 DOM，而 Core 的载荷是对的：我用一个探针直接调 `create_goal` 与
`list_goals`，两个数字都在（`steps_total=3, steps_done=0`）。**差异点没有定位出来**（壳的刷新时机？
owner 过滤？卡片渲染分支？），所以我把这段断言**撤回**了，而不是留一条红门或一条假绿。

现在的状态是：**Core 与卡片的实现都在、单元/静态门绿、既有旅程绿，但「卡片在真浏览器里显示这一步数」
没有证据**。下一次碰它时第一件事就是定位这个差异。

## 5. 边界（这一片**没有**证明的）

- **浏览器里没有看到过「第 N/M 步」**（见 §4）；
- **`goal_completed` 事件仍不存在**：这一片只让「进度可读」，没有让「完成」可判定；
- **没有排序/百分比**：只给了两个数字，卡片不做比例条、不算百分比（与「不给内在状态打分」同一取向）；
- **陈旧数据风险**：`steps_total` 是读时算的；步骤表若被手工改过，卡片会跟着变（这是对的），但没有
  任何提示说「计划变过」；
- 移动端与视觉没有做；没有真机目视。