---
feature: phone-width-no-overflow
status: 已实现并复测（P-272：390px 下不横向溢出；视觉审查未做）
updated: 2026-10-27
---

# P-272：390px 下不横向溢出

## 1. 为什么做这个

六十多个切片边界里都写着「移动端与视觉没做」。这是那句**第一次变成可验证的东西**：
把视口压到 390x844，断言**页面不横向滚动**，并留一张截图。

## 2. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS at phone width the window does not scroll sideways
    INNER_SPACE_E2E_OK 52 step(s)     (51 -> 52)

截图落在 output/playwright/inner-space/inner-space-mobile.png（62967 字节）。

## 3. 边界（重要）

**没有做视觉审查**：本次所用模型不支持图像输入，**我读不了那张截图**——它存在，但我没看过。
所以「移动端没做」这句话**只是变小了，没有消失**：溢出被排除了，但**布局、字号、触控目标、安全区**都没查。

其它：**只有一个视口宽度**（390），没有 320 / 平板；**没有真机**；**没有跑全量 pytest**。
