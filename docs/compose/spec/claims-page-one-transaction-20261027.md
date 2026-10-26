---
feature: claims-page-one-transaction
status: 已实现并复测（P-268：总数与列表同源）
updated: 2026-10-27
---

# P-268：总数与列表同源

## 1. 缺的是什么（P-267 自己写下的）

P-267 先 `COUNT(*)`、再取一页：两条语句之间若有写入，**披露的总数会和它描述的列表差一条**。
「一个事实一个来源」在这里被违反了一次——两个数字来自两次读。

## 2. 这一片做了什么

- `Metacognition.claims_page(limit)`：**同一事务**里先数、再取；返回 `(rows, total)`；
- `metacog.claims` 改用它，删掉独立的 `count_claims()`（不留下没人读的方法）；
- `tests/test_claims_page_snapshot.py`：空库 → (0, [])；写 7 条 → `total=7`、页 5 条；`limit=50` → 7 条；
  并断言 **页长永远不超过 total**。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_claims_page_snapshot.py -q
    1 passed

    $ cd core && uv run pytest -c pytest.ini ../tests/test_limited_reads_inventory.py ../tests/test_no_contradictory_disclosures.py -q
    12 passed        (披露账本没有因为这次改动退回去)

    $ cd core && uv run ruff check src/sora/cognition/world.py src/sora/ipc/handlers/memory.py
    All checks passed!

## 4. 边界

**同源不等于同一快照语义**：SQLite 上这是一个读事务，写入被挡在外面，但**没有** `BEGIN IMMEDIATE`，
并发写者仍可能在事务结束后立刻改变总数（那是正常的因果）；
**没有并发压力测试**：本片没有真的制造「数完立刻写」的竞态来证明旧写法会错（那需要注入钩子）；
**没有跑全量 pytest**；移动端与视觉没做。
