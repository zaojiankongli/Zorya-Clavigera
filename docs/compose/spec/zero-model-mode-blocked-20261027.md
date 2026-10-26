---
feature: zero-model-mode-blocked
status: 部分完成（P-265：零模型开关做了，但这条旅程跑不进零模型）
updated: 2026-10-27
---

# P-265：零模型开关做了，但这条旅程跑不进零模型

## 1. 做了什么

`inner-space.e2e.mjs` 的 env 块加了一个开关：`SORA_E2E_ZERO_MODEL=1` 时把 profile 换成 `offline-v1`、
并去掉 fixture 网关的三个变量；此时旅程末尾**断言**这一页必须是 `record` 且卡片上有记录标注。
默认（不设该变量）行为完全不变。

## 2. 量到的

用 `SORA_E2E_ZERO_MODEL=1` 跑：

    INNER_SPACE_E2E_FAIL locator.selectOption: Timeout 30000ms exceeded.

**这条旅程在零模型下跑不到日记那一步**——前面有步骤依赖模型（模型/Provider 的下拉就是其中之一）。
所以「把开关搭在现有旅程上」这条路**走不通**，需要**一条独立的零模型旅程**。

## 3. 默认路径没有被破坏

    PASS diag page: isRecord=false kind=written
    INNER_SPACE_E2E_OK 50 step(s)

## 4. 边界

**开关目前是死代码**：没有任何一次通过的运行走过它（零模型下旅程先红）。留着是为了下一片把它挪进
独立的零模型旅程；如果下一片不做，就该删掉。
**记录页标签仍无浏览器证据**；回包慢没查；移动端与视觉没做。
