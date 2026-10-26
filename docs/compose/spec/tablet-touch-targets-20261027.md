---
feature: tablet-touch-targets
status: 已实现并复测（P-275：768px 上 30/40 太小 -> 0；规则推到 1024px）
updated: 2026-10-27
---

# P-275：平板宽度第一次被量

## 1. 先量（不猜）

把同一段测量搬到 768x1024 上：

    PASS diag tablet: {"total":40,"small":30,"over":false}

**40 个控件里 30 个小于 44px**，横向不溢出。原因很清楚：P-274 的规则写的是 `max-width: 480px`，
**平板刚好在它外面**。

## 2. 修法：同一条规则推到 1024px

    @media (max-width: 1024px) { button, [role="button"] { min-width: 44px; min-height: 44px; } }

桌面（1280 及更宽）仍然一行没动。

## 3. 修后（同一段测量）

| 视口 | total | small | over |
|---|---|---|---|
| 390x844 | 19 | 0 | false |
| 768x1024 | 40 | **0** | false |

## 4. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS diag touch:  {"total":19,"small":0}
    PASS diag tablet: {"total":40,"small":0,"over":false}
    INNER_SPACE_E2E_OK 54 step(s)     (53 -> 54)

两个视口各自有硬断言：**不许有 44px 以下的控件、不许横向溢出**。

## 5. 边界

**1024px 以上（桌面）仍不设下限**：那是鼠标环境，规则刻意不覆盖；**没有 1025~1280 之间的中间宽度**；
**没有真机、没有触控实测**；**视觉审查仍未做**（模型不支持读图）；**没有跑全量 pytest**。
