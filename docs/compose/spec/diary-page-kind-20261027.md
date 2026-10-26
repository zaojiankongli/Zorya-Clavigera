---
feature: diary-page-kind
status: 结案（P-263：这一页是 `written`，不是 `record`——所以没有记录标签是对的）
updated: 2026-10-27
---

# P-263：这一页是 `written`，不是 `record`

## 1. 量到的

在 `diary-today` 上加了一个 `data-source-kind`（永久可观测性），旅程里直接读：

    diag page: isRecord=false kind=written answer={"type":"diary.state","written":false,"kind":null}

**`kind=written`。** 也就是说卡片上那一页是**她写的一页**，不是记录页。
所以 `isRecord=false` **不是 bug**——`DiaryCard` 的 `v-if="today.source_kind === DIARY_KIND_RECORD"` 判断是对的。

## 2. 为什么会这样

这条旅程的 Core 带着**测试用模型**（所以「她」写出了正文页）。离线记录页只在**完全没有模型**时才会被写出。
也就是说：**在这条旅程里永远产不出记录页**——不是因为产品坏了，而是因为环境不是零模型。

## 3. 结案

P-209/P-210 的记录页标签要拿浏览器证据，必须**在零模型的旅程里做**（或像 P-245 那样用命令级单测，
那条已经有了：`kind == "record"` 且内容以「今天记下的事：」开头）。
**本片不改产品行为**，只把「为什么看不到标签」从猜测变成事实。

## 4. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS diag page: isRecord=false kind=written ...
    INNER_SPACE_E2E_OK 50 step(s)

## 5. 边界

**记录页标签仍无浏览器证据**（现在知道原因了：需要零模型旅程）；
**没有做零模型旅程**；回包慢的原因仍未查；移动端与视觉没做。
