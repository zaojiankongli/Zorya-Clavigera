---
feature: has-more-same-read
status: 已实现并复测（P-269：`has_more` 与列表同源的账，现在有门）
updated: 2026-10-27
---

# P-269：`has_more` 与列表同源的账，现在有门

## 1. 先查了一遍（审计）

四家 `HAS_MORE_FLAG` 都已经是「多取一条再判断」：`memory.search`（`limit + 1` → `more = len(hits) > limit`）、
`evidence.recent`、`conversation.list`、`identity.history` 同型。也就是说 **P-268 那个病在这里不存在**——
但**没有任何门拦着未来有人把它分成两次读**。

## 2. 这一片做了什么

`test_a_more_flag_reads_one_more_than_it_shows`：`HAS_MORE_FLAG` 里每个读数，源码必须**既多取一条**
（`limit + 1`）**又**从这次读取得出判断（`has_more` / `more = len(` / `capped`）。
配一条**负对照** `test_the_overshoot_probe_sees_both_shapes`：探针对「两次读」必须说不、对「多取一条」必须说是。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_limited_reads_inventory.py -q
    11 passed

    $ cd core && uv run ruff check src ../tests scripts ../scripts
    All checks passed!

## 4. 边界

**这是文本门，不是语义门**：它拦的是「取数时不加一」，拦不住「加了却用另一次读取判断」；
**审计结论是「目前都对」**：本片没有修复任何产品缺陷，只把一条性质变成了会红的账；
**没有跑全量 pytest**；移动端与视觉没做。
