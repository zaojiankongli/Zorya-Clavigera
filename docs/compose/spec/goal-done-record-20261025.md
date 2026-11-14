---
feature: goal-done-record
status: 已实现并复测（P-199：做完的目标可以点开看「何时、按什么条件」）
updated: 2026-10-25
---

# P-199：做完的目标可以点开看记录

## 1. 缺的是什么

做完的目标现在留在卡片上（P-178）、有日期（P-180）、会被截断并说明（P-182），但**它仍然只是一行字**：
读的人看不到「它是什么时候做完的」「当初算完成的条件是什么」——而这条记录**恰恰是判断「这次算不算做完」的依据**。

## 2. 这一片做了什么

- 每条做完的标题变成**可点的一行**（`goal-done-open`），点开显示 `goal-done-record`：
  - **做完于（日期）**；
  - **当时的条件**（`success_criteria`），没写过就明说「当时没有写下完成的条件。」——**缺的条件是事实，不是省略**；
- 一次只开一条（这是回看，不是第二个列表）；
- 再点一次即收起。

## 3. 旅程第一次跑就把一处脆点撞出来了

那个展开块里也有 `.goal-done-day` 这类元素，而**后面 P-182 那一步要数「做完那一行里有几个日期」**。
我的新步骤把它打开后没关，于是 P-182 读到 **5 !== 3**。

修法：新步骤在断言后**再点一次收起**，并等 `goal-done-record` **detached**；这条也固定进了门
（`test_the_journey_closes_the_record_again`）。**共享页面的 e2e 步骤，打开的东西要负责关上**。

## 4. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_goal_done_record.py -q
    3 passed          # 可点开 / 记录说清何时与按什么 / 旅程必须收起

    $ cd core && uv run python scripts/e2e_goal.py
    PASS a finished goal opens a record of when and against what
    goal e2e passed 19 step(s)      (18 -> 19)

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

## 5. 边界（这一片**没有**证明的）

- **记录只有三个字段**：标题、做完时间、条件。没有「耗时」「做过几步」「当时的理由」（`goal.explain` 有部分，
  但那是给**未终止**目标设计的，本片没有接）；
- **没有从记录里做任何事**：不能「重开」，也改不了条件（「做完了」仍是终态，与 §4 一致）；
- **时间来自 `updated_at`**：如果一个做完的目标被别的写路径碰过，显示的会是**碰过的时间**（P-181 已记过同类风险）；
- **一次只开一条**：两条记录不能同时看；
- 移动端与视觉没做；没有真机目视。