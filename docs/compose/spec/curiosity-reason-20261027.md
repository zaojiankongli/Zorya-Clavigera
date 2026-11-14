---
feature: curiosity-reason
status: 已实现并复测（P-242：每个问题都有来由）
updated: 2026-10-27
---

# P-242：每个问题都有来由

## 1. 缺的是什么

`origin` 是**二元的**（`person` / `her`）：界面上「她想到的」把 `derived:goal_paused` 与
`derived:ritual_missed` 混成一类——**人看不出她为什么在这时候想到这个**。

## 2. 这一片做了什么

- **Core 决定一次**：`curiosity.list` 每条多一个 `origin_reason`——
  - `derived:goal_paused` → 「因为那个目标搁了几天」
  - `derived:ritual_missed` → 「因为那个仪式错过了」
  - **人提的**或没有规则 → `None`（**不发明不存在的来由**）；
- **壳只负责显示**：小字优先显示 `origin_reason`，没有时退回「你提的／她想到的」；
- 单测固定三种情形（两种规则、人的问题、无名来源），旅程固定「规则产生的那个问题说出了规则」。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_curiosity_origin.py -q
    5 passed

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS  a derived question says which rule produced it
    INNER_SPACE_E2E_OK 48 step(s)     (47 -> 48)

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

## 4. 一次旅程失败与它的真因

第一次跑旅程：**我的新步骤通过**，但后面「刷新后消息时间不变」那条红了。原因不是时间：我的步骤
**结束时停在「记忆」视图**，而后续步骤假定在「相伴」——**同一页面的状态被上一步留在别处**。
加回 `goTo("相伴")` 后 48 步全绿。**旅程步骤必须把它打开的视图关掉**（这不是第一次由我本人犯）。

## 5. 边界（这一片**没有**证明的）

- **只有两条规则有文案**：将来新增 `derived:*` 规则时，文案表不更新就**静默退回**「她想到的」——
  没有门检查「每个 producer 规则都有文案」；
- ~~**文案是中文常量**：与 `TRIGGER_REASONS` 是两套~~ —— **P-270 查清了：两个键空间回答不同的问题，各有双向覆盖门，不是欠账**；只补了一道「键不许混用」的门。
- **已决定的那半没有 `origin_reason`**（同 P-239 的边界）；
- **只有一条旅程断言**：『因为那个目标搁了几天』；另一条规则（仪式错过）只有单测覆盖；
- 移动端与视觉没做。