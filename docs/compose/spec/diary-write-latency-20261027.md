---
feature: diary-write-latency
status: 已实测（P-271：点一下到有回话，约 4.0 秒——不是二十秒）
updated: 2026-10-27
---

# P-271：点一下到有回话，约 4.0 秒——不是二十秒

## 1. 量到的

旅程里加了一个计时：点「写今天这一页」的瞬间 → 卡片上出现回话的瞬间。

    PASS diag write latency ms: 4028
    INNER_SPACE_E2E_OK 51 step(s)   (50 -> 51)

**约 4.0 秒。**

## 2. 这句读数推翻了什么

P-261 里我写过「**写页路径很慢**（回包 >20 秒）」。那是**错的**：

- 那个 20 秒是**我自己设的等待窗口**，不是测出来的耗时；
- 后来真正卡住的是**等页面出现**（`diary-today`），不是等回话；
- 真实耗时约 4 秒——包含 `props.refresh()` 与重渲染，是**用户可见**的完整一圈。

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS diag write latency ms: 4028
    INNER_SPACE_E2E_OK 51 step(s)

## 4. 边界

**一次读数，不是分布**：没有连测十次取中位数，也没有断言「必须小于 N 秒」——那会变成 flaky 的毫秒断言（本仓纪律明确禁止）；
**看不出 4 秒花在哪一段**：Core 处理、`refresh()` 的两次读、重渲染，三者没有分开计时；
**没有跑全量 pytest**；移动端与视觉没做。
