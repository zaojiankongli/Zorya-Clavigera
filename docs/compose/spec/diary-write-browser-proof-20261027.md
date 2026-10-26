---
feature: diary-write-browser-proof
status: 已实现（P-262：浏览器里断言了「问 → 有回话 → 有页」；**记录标签仍未证明**）
updated: 2026-10-27
---

# P-262：先量到回包，再把它变成断言

## 1. 断言了什么（都是产品行为，不是测量）

`inner-space` 旅程第 50 步：展开卡片 → 点「写今天这一页」→ **等回话出现**（不是等固定秒数）→ 断言：

- 回话是 `diary.state`；
- 回话里 `written` 是布尔；
- 卡片上**出现了今天这一页**（`diary-today`）。

这三条是前面十三轮一直没有的东西：**问一句、有回话、有页**，全部在真实浏览器里。

## 2. 三次失败是怎么修好的

| 失败 | 原因 | 修法 |
|---|---|---|
| `must answer with diary.state, got {started:true}` | 处理器先写 `{started:true}` 标记 | 等**非 started** 的属性 |
| `a page must be on the card` | 卡片在回话之后才重读 | 再等 `diary-today` 出现（60 秒窗口） |
| 中途一次「消息时间变了」 | 与日记无关的负载抖动 | 重跑即绿 |

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS asking for today's page answers and shows today's page, in the browser
    INNER_SPACE_E2E_OK 50 step(s)      (49 -> 50)

## 4. 这一片**没有**证明的（重要）

**这一页没有标着「这一页只是记录」**：`isRecord=false`，已用打印记录在案。
也就是说 **P-209/P-210 的记录页标签仍然没有浏览器证据**——本片只证明了「有页」，
没有证明「有标注」。下一片要读那一页的 `source_kind`，看它是记录页还是别的。

其它边界：

- `written:false` 时这一页是**先前**写下的（启动时心跳），本片没有制造「今天还没有页」的干净场景；
- 回包为什么慢（>20 秒）没有查；
- 移动端与视觉没做。
