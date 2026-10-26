"""总数与列表必须同源（P-268）。

P-267 先数一次、再取一页：两条语句之间如果有写入，`total` 与它描述的列表就会差一条。
这一片把两者放进同一个事务，并让这条性质可以被断言：**返回的条数永远不超过 total**。
"""

from __future__ import annotations

from sora.cognition.world import Metacognition
from sora.store import apply_migrations, create_engine, dispose_engine


async def test_rows_and_total_come_from_one_read(tmp_path) -> None:
    engine = await create_engine(tmp_path / "claims.db")
    await apply_migrations(engine)
    world = Metacognition(engine)

    rows, total = await world.claims_page(limit=5)
    assert total == 0 and rows == []

    for i in range(7):
        await world.assess(query=f"q{i}", hit_count=2, top_confidence=0.5)

    rows, total = await world.claims_page(limit=5)
    assert total == 7
    assert len(rows) == 5
    assert len(rows) <= total, "a page can never exceed the total it reports"

    rows, total = await world.claims_page(limit=50)
    assert total == 7 and len(rows) == 7
    await dispose_engine(engine)
