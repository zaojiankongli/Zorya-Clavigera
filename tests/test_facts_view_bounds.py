"""The facts view must be bounded and must not grow with the fact database.

core.snapshot and memory.working both call user_model_facts. It had no LIMIT, so
on a database with 10000 facts it materialised and serialised every row: measured
9.65 ms at 2000 facts and 53.30 ms at 10000, growing linearly with the whole
snapshot command (79 ms at 10000 facts).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.store import CognitionStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    eng = await create_engine(tmp_path / "facts.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def _seed(engine: AsyncEngine, count: int) -> None:
    async with engine.begin() as conn:
        for i in range(count):
            await conn.execute(
                text(
                    "INSERT INTO assertions (id, subject, predicate, object, confidence, "
                    "status, created_at, updated_at) VALUES (:id, 'user', 'likes', :o, 1.0, "
                    "'active', :ts, :ts)"
                ),
                # Distinct, monotonically increasing timestamps so "newest
                # first" is unambiguous (a minutes-only format wraps at 60).
                {
                    "id": f"a{i}",
                    "o": f"item{i}",
                    "ts": f"2026-09-22T{i // 3600:02d}:{(i // 60) % 60:02d}:{i % 60:02d}+00:00",
                },
            )


async def test_facts_view_is_bounded_by_default(engine: AsyncEngine) -> None:
    """A large fact database must not produce an unbounded payload."""
    await _seed(engine, 1500)
    cog = CognitionStore(engine)
    facts = await cog.user_model_facts()
    assert len(facts) == 200, f"default limit not applied: {len(facts)} rows"
    # Newest first, so the newest fact is present and the oldest is not.
    assert facts[0]["object"] == "item1499"
    assert "item0" not in {fact["object"] for fact in facts}


async def test_facts_view_honours_an_explicit_limit(engine: AsyncEngine) -> None:
    await _seed(engine, 500)
    cog = CognitionStore(engine)
    assert len(await cog.user_model_facts(limit=10)) == 10
    assert len(await cog.user_model_facts(limit=2000)) == 500


@pytest.mark.parametrize("bad", [0, -5, 10**9, "nonsense", None])
async def test_facts_view_clamps_invalid_limits(engine: AsyncEngine, bad) -> None:
    """A bad limit must clamp, not raise or run unbounded."""
    await _seed(engine, 300)
    cog = CognitionStore(engine)
    facts = await cog.user_model_facts(limit=bad)  # type: ignore[arg-type]
    assert 1 <= len(facts) <= 2000


async def test_facts_view_does_not_grow_with_the_fact_count(tmp_path: Path) -> None:
    """The payload size must be the same at 500 and 5000 facts.

    This is the property that matters: the view is a snapshot field, so its cost
    must not scale with the database. Asserted on row count, not on time.
    """
    sizes = []
    for count in (500, 5000):
        eng = await create_engine(tmp_path / f"f-{count}.db")
        try:
            await apply_migrations(eng)
            await _seed(eng, count)
            sizes.append(len(await CognitionStore(eng).user_model_facts()))
        finally:
            await dispose_engine(eng)
    assert sizes[0] == sizes[1] == 200, sizes
