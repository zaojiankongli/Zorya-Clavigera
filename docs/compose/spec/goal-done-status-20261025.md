---
feature: goal-done-status
status: 已实现并复测（P-178：做完的目标不再从卡片上消失）
updated: 2026-10-25
---

# P-178：她做完一件事，那条目标不该消失

## 1. 缺的是什么

`advance_goal` 在**最后一步**完成时写的是 `status = "done"`（Core 为老客户端保留这个词，见
`GOAL_DONE_STATUS` 的注释），而卡片的「最近做完」只读 `status = "completed"`。于是：

- 它不在工作列表里（已终止）；
- 也不在「最近做完」里（那个词不匹配）；

**一条做完的目标从界面上彻底消失了** ✗。这正是路线图里「`goal_completed` 不可判定」的用户侧表现。

## 2. 这一片做了什么

- **壳**：`refreshGoals` 从 6 个读变 7 个——**两个终止词都读**（`completed` 与 `done`），合并进
  `goalsCompleted`；
- 不动 Core 的写入词（`done` 是刻意的向后兼容，改它会打断老客户端）；

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_goal_done_status.py ../tests/test_goal_progress_surface.py ../tests/test_goal_writers_broadcast.py -q
    9 passed          # Core 能列出 done / 壳两个词都读并合并 / P-176 的计数 / P-177 的广播

    $ shell: pnpm lint
    exit=0

    $ cd core && uv run python scripts/e2e_goal.py
    PASS a finished plan moves to 最近做完 instead of vanishing
    goal e2e passed 16 step(s) / GOAL_UI_E2E_OK      (15 -> 16)

**负对照**：删掉壳的 `status: "done"` 那个读 → `test_the_shell_reads_both_terminal_words_and_merges_them`
当场红；还原后 9 passed。

## 4. 过程中修掉的第二处「容器已存在」竞态

加断言时它先红了一次：`goal-completed` 这个容器**在旅程里早已存在**（前面那条三步计划已经完成），
于是 `waitFor({state:"visible"})` 立刻返回，而 `innerText()` 读到的是**刷新前**的内容。改成
`waitForFunction` 等**这条目标自己的文字**。这与 P-174/P-175 是同一类：**等容器 ≠ 等数据**。

## 5. 边界（这一片**没有**证明的）

- **只修了壳的读**：Core 仍然写 `done`，任何**别的**读面（比如脚本、别家客户端）若不认这个词，看到的
  仍是一个「不存在」的目标——这一片没有统一词汇；
- **`goal_completed` 事件仍不存在**：完成依然只靠 `goal.state` 推送 + 壳重读；
- **没有真机双眼**（16 步是 headless Chromium）；
- **`done` 与 `completed` 同时在库里的情形没测**（理论上同一个目标只会是其一，但没有 ASSERT 拦住两者并存）。