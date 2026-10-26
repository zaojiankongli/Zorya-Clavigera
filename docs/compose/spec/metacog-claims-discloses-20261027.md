---
feature: metacog-claims-discloses
status: 已实现并复测（P-267：最后一条「截断不说」的读数说了；门也长了牙）
updated: 2026-10-27
---

# P-267：最后一条「截断不说」的读数说了

## 1. 缺的是什么

`metacog.claims` 接受 `limit`，但回包里只有 `claims`——**截断不说**。它是 `CAPPED_UNDISCLOSED` 里最后一项。

## 2. 这一片做了什么

- `WorldModel.count_claims()`：一条 `COUNT(*)`；
- `metacog.claims` 回包多 `total` 与 `capped`（`len(claims) < total`）；
- 把它从 `CAPPED_UNDISCLOSED` 移到 `HAS_TOTAL`——**修完回来销账**；
- **给门长牙**：`test_a_declared_gap_must_still_be_a_gap` 会红，只要某个登记在 `CAPPED_UNDISCLOSED` 的读数
  其实已经在披露（`total` / `has_more` / `cursor`）——以前它只检查「条目还存在」，不检查「还是不是缺口」。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_limited_reads_inventory.py -q
    9 passed        (7 -> 9: two new ones, one of them a negative control)

    $ cd core && uv run pytest -c pytest.ini ../tests/test_limited_reads_inventory.py ../tests/test_totals_are_disclosed.py ../tests/test_no_contradictory_disclosures.py ../tests/test_no_invented_page_sizes.py -q
    19 passed

    $ cd core && uv run ruff check src ../tests
    All checks passed!

**负对照**：`test_the_disclosure_probe_sees_both_shapes` 证明探针能分别说「有披露」与「没披露」；
没有它，`_discloses` 恒真或恒假都会让上面那条门变成装饰。

## 4. 边界

**是新门、没有历史失败**：它只在下次有人修了却忘了销账时才会红；**没有跑全量 pytest**（本片只跑相关四门）；
`total` 是一次独立 COUNT：与列表不是同一快照，中间的写入会让它们差一条（已知、未修）；移动端与视觉没做。
