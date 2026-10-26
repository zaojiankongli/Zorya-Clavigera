---
feature: midwidth-measured
status: 已测量并作出决定（P-277：1100px 上 30 个控件仍小于 44px，刻意不修）
updated: 2026-10-27
---

# P-277：1100px 上 30 个控件仍小于 44px（刻意不修）

## 1. 量到的

    PASS diag midwidth: {"total":40,"small":30,"over":false}

和预期一致：P-275 的 44px 规则止于 1024px，1100px 落在它外面。**横向不溢出。**

## 2. 决定（而不是留白）

**桌面宽度刻意保留紧凑控件**：鼠标指针不需要 44px 的命中区，把它强行放大只会让桌面变松。
所以这一段**只断言溢出，不断言尺寸**，并把 30 这个数字打印出来——
**这是一个决定，不是一个遗漏**。如果将来要支持触屏笔记本，这个决定要重新审。

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS diag touch:    {"total":19,"small":0}
    PASS diag tablet:   {"total":40,"small":0,"over":false}
    PASS diag midwidth: {"total":40,"small":30,"over":false}
    INNER_SPACE_E2E_OK 55 step(s)     (54 -> 55)

## 4. 边界

**30 个未修**（刻意）；**没有中间宽度的视觉检查**；**没有真机**；**视觉审查仍未做**（模型不支持读图）；
**没有跑全量 pytest**。
