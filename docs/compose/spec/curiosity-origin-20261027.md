---
feature: curiosity-origin
status: 已实现并复测（P-239：队列说清「这是谁的主意」）
updated: 2026-10-27
---

# P-239：队列说清「这是谁的主意」

## 1. 缺的是什么

队列里现在有两种问题：**她想到的**（producer 规则推导）与**你提的**（P-238 的输入框）。界面把它们
**并排显示、长一个样**——一列问题读起来像**同一个声音**。

## 2. 这一片做了什么

- **Core 决定一次**：`curiosity.list` 给每条加 `origin`（`person` / `her`），由 `_curiosity_origin(row)` 判；
- **壳只负责显示**：每条前面一枚小字「**你提的**」/「**她想到的**」（`curiosity-origin-<id>`）；
- **未知来源默认是她**：沉默不该被读成「你提的」；
- 单测钉住三种情形（`person` / `derived:*` / 空与未知），旅程钉住「你提的那条被标成你提的」。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_curiosity_origin.py -q
    3 passed

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS  a question the person added is marked as theirs
    INNER_SPACE_E2E_OK 47 step(s)     (46 -> 47)

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

## 4. 边界（这一片**没有**证明的）

- **只有两种来源**：`origin` 是二元判断，`derived:goal_paused` 与 `derived:ritual_missed` **看不出区别**——
  「她为什么想到这个」还不在界面上；
- **已决定的那半没有 origin**：`decided` 列表仍只有 `问过了 / 先不问`（P-213），本片没给它加；
- **`source` 仍是自由文本**：把 `person` 写成别的词就会落到「她想到的」，没有 CHECK 约束（对照 P-211 的教训）；
- **没有在浏览器里看过「她想到的」那一枚**：旅程只断言了「你提的」出现（那条队列里恰好只有人提的那一条）；
- 移动端与视觉没做。