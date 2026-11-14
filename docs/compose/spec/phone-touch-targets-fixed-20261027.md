---
feature: phone-touch-targets-fixed
status: 已实现并复测（P-274：15 -> 0，门从「不许变多」改成「不许有一个」）
updated: 2026-10-27
---

# P-274：15 -> 0

## 1. 修法

`shell/src/theme.css` 末尾加一条**只在手机上生效**的规则：

    @media (max-width: 480px) {
      button, [role="button"] { min-width: 44px; min-height: 44px; }
    }

桌面布局一行没动——它在这个媒体查询之外。

## 2. 量到的（同一段测量，修前 / 修后）

| | total | small |
|---|---|---|
| P-273 修前 | 19 | **15** |
| P-274 修后 | 19 | **0** |

## 3. 门也跟着改了

P-273 的门是「不许变多」（`small > 15`）。修完之后它**必须**收紧，否则「15」就成了新的地板：
现在是 **`small !== 0` 即红**——任何一个手机控件回到 44px 以下都会红。

## 4. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS diag touch: {"total":19,"small":0} []
    INNER_SPACE_E2E_OK 53 step(s)

## 5. 边界

**只覆盖 480px 以下**：平板宽度没有量；**44px 是下限，不是舒适值**（图标按钮现在 44x44，仍然过密）；
**没有真机**；**没有触控实测**；**视觉审查仍未做**（模型不支持读图）；**没有跑全量 pytest**。
