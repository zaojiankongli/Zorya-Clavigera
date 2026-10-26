---
feature: project-steps-disclose
status: 已实现并复测（P-226：步骤列表第一次说清自己是一段）
updated: 2026-10-26
---

# P-226：步骤列表第一次说清自己是一段

## 1. 缺的是什么

`PROJECT_LIMITS.steps = 10` 决定了项目面板最多列 10 步——而**界面什么都不说**。用户滚到底会以为那就是全部。

## 2. 这一片做了什么（以及一处重要的发现）

- **壳**：步骤列表上方一行「**显示 N 步**」，`has_more` 为真时「，更早的没列出」，否则「，**已经是最早的一步**」；
- 旅程 `life-project` 补一条：这行出现且匹配「显示 N 步」。

**我一开始写错了方向**：先给 handler 加了 `limit + 1` 与新的 `more` 字段。全量 pytest 立刻红——
`test_latest_step_read_serves_the_activity_card` 断言 `has_more is True`，而我的 +1 把 store 自己的阈值**移了一位**。

看代码才发现：**store 一直在回答 `has_more` 与 `watermark`**，只是**面板从来没读过它**。所以正确的修法不是加一个新标志，
而是**读已有的那个**——否则同一页会同时存在两个真相。handler 已回退。

**账本也跟着改对了**：`project.step.execute` 本来被记在 `CAPPED_UNDISCLOSED`（「有上限、不说话」），但它一直带游标与 `has_more`，
属于 `PAGED`。现在 `PAGED` **2 条**（`conversation.history` + 它），`CAPPED_UNDISCLOSED` **3 条**。

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_life_project.py
    PASS  the steps list says how many it is showing
    LIFE_PROJECT_E2E_OK 16 step(s)     (15 -> 16)

    $ cd core && uv run pytest -c pytest.ini ../tests/test_autonomy_config.py -q -k latest_step
    1 passed          # 回退 handler 之后，catch-up 的 has_more 契约恢复

    $ cd core && uv run pytest -c pytest.ini ../tests/test_limited_reads_inventory.py -q
    6 passed          # PAGED 2 条 / HAS_MORE_FLAG 2 条 / CAPPED_UNDISCLOSED 3 条

## 4. 边界（这一片**没有**证明的）

- **「更早的没列出」那一半没有浏览器证据**：旅程里的项目只有 2 步，`has_more` 为假，走的是「已经是最早的一步」分支；
- **账本按函数名归类**：`project_step` 同时服务 `project.step.execute` 与 `project.step.list`，两者在账上共享一格；
- **`has_more` 来自 store 的分页逻辑**，与「面板显示 10 条」不是同一个概念：如果 store 的页比面板的 10 更小，两者会不一致（本片没验证）；
- **空列表没有说明**：「已经是最早的一步」只在非空时出现；
- 移动端与视觉没做。