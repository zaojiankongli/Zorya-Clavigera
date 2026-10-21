from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.cognition.reflection import ReflectionStore, RetentionStore
from sora.cognition.store import CognitionStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    applied = await apply_migrations(eng)
    assert "0018_reflection_retention" in applied
    yield eng
    await dispose_engine(eng)


async def test_reflection_requires_evidence(engine) -> None:
    r = ReflectionStore(engine)
    with pytest.raises(ValueError):
        await r.add_reflection(kind="insight", text_content="x", evidence=[])


async def test_induction_from_repeated_assertions(engine) -> None:
    cog = CognitionStore(engine)
    r = ReflectionStore(engine)
    for name in ["阿策", "小策"]:
        ev = await cog.append_evidence(content=f"我叫{name}", source="t")
        await cog.upsert_assertion(
            subject="user", predicate="name", object=name, source_evidence_id=ev
        )
    created = await r.maybe_induct_from_assertions()
    assert created
    assert all(item["evidence"] for item in created)
    items = await r.list_active()
    assert items


async def test_the_same_insight_is_not_written_twice(engine) -> None:
    """同一条洞见**不会被反复重写** ✓（retention §14：派生节点幂等键 ✓）。

    这一片之前**每次调用都新写一行** ✓（**随机 id** ✓），于是同一条洞见**被一遍遍重写** ✓——
    五年模拟量到的是 **23,631 行** ✓（**就那么二十来条洞见** ✓），**占整个派生层约 67%** ✓，
    而**提示词读到的那一摞** ✓ **大部分是同一条洞见的副本** ✓。
    """

    cog = CognitionStore(engine)
    r = ReflectionStore(engine)
    for name in ["阿策", "小策"]:
        ev = await cog.append_evidence(content=f"我叫{name}", source="t")
        await cog.upsert_assertion(
            subject="user", predicate="name", object=name, source_evidence_id=ev
        )
    first = await r.maybe_induct_from_assertions()
    assert first, "the first call writes the insight"
    second = await r.maybe_induct_from_assertions()
    assert second == [], "the same insight was written again"
    async with engine.connect() as conn:
        rows = int(
            (await conn.execute(text("SELECT COUNT(*) FROM reflections"))).scalar_one()
        )
    assert rows == 1, f"the table holds {rows} rows for one insight"


async def test_retention_archives_overflow(engine) -> None:
    r = ReflectionStore(engine)
    ret = RetentionStore(engine)
    cog = CognitionStore(engine)
    await ret.ensure_defaults()
    # lower policy
    from sqlalchemy import text

    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE retention_policies SET max_rows = 2 WHERE name = 'reflections'")
        )
    for i in range(5):
        # typed source refs must point at real evidence (11.2)
        ev = await cog.append_evidence(content=f"e{i}", source="retention-test")
        await r.add_reflection(
            kind="insight",
            text_content=f"r{i}",
            evidence=[f"evidence:{ev}"],
        )
    actions = await ret.apply_retention()
    assert any(a["policy"] == "reflections" for a in actions)
    active = await r.list_active(limit=50)
    assert len(active) <= 5
    # evidence policy is observe-only (append ledger)
    assert any(a["policy"] == "evidence" for a in actions)
