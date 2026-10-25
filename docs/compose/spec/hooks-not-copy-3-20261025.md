---
feature: hooks-not-copy-3
status: 已实现并复测（P-186：再转两条——目标成功条件、她的一天所在的那一行）
updated: 2026-10-25
---

# P-186：再转两条读文案的断言

## 1. 转了什么

1. **目标的成功条件**（`goal-criterion`）：旅程原来只断言「文本里有 算完成的条件」。这条断言的对象
   恰恰是**「做完了」要被检查的那个条件**——它不能在文案换一句话时看起来还在、也不能在钩子被改名时静默
   通过。现在按钩子等它出现。
2. **生活卡的「阶段」行**（`life-stage`）：卡上一直有这一行，但旅程从没点过它；文案改一次就可能让
   断言和实现对不上而无人知道。

账本随之更新：被引用 159 → **161**，ASSERTED_ELSEWHERE 48 → **46**。

## 2. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_goal.py
    goal e2e passed 18 step(s) / GOAL_UI_E2E_OK

    $ cd core && uv run python scripts/e2e_busy.py
    busy e2e passed 11 step(s) / SHELL_BUSY_E2E_OK

    $ cd core && uv run pytest -c pytest.ini ../tests/test_shell_testid_inventory.py -q
    4 passed          # 桶无过期条目、数字与文档一致

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

（这两条断言都是**等待**，不是新的「检查通过」：等待失败本身就会让旅程红，所以用例数不变，覆盖变强。）

## 3. 边界（这一片**没有**证明的）

- **只是等它出现**：没有断言里面就是那句成功条件（那需要把两处文案绑在一起，反而更脆）；
- **`life-stage` 只在「有阶段」时渲染**：旅程能等到，是因为这个数据根里有阶段；一个干净库能不能等到，
  本片没有证明；
- **还剩 46 条**在 `ASSERTED_ELSEWHERE` 里，仍是人工判断；
- 移动端与视觉没做；没有真机目视。