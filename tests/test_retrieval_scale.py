"""Retrieval must not degrade as the fact database grows.

The retention spec §15 requires that current-state queries do not visibly degrade
because of large history. The entity_exact route compared lower(object) and
lower(subject) with no index on those expressions, so SQLite scanned every
assertion: measured 0.32 ms at 500 facts and 2.48 ms at 5000, growing linearly.

The evidence here is the query plan, which is a property of the schema and the
statement and does not move with machine load. Timing is deliberately NOT
asserted: an earlier version of this file asserted a median under 2 ms and it
flaked, which is the same mistake the handoff document warns about for every
other measurement in this pass. A wall-clock assertion on a shared desktop is a
flaky test, not a regression guard.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.store import CognitionStore, preprocess_chinese
from sora.store import apply_migrations, create_engine, dispose_engine

ENTITY_EXACT = (
    "SELECT a.id FROM assertions a WHERE a.status = 'active' "
    "AND (lower(a.object) = 'item17' OR lower(a.subject) = 'item17') "
    "ORDER BY CASE WHEN lower(a.object) = 'item17' THEN 0 ELSE 1 END, "
    "a.confidence DESC, a.id ASC LIMIT 64"
)
# EXPLAIN cannot take bound parameters, so the plan text is one standalone literal.
# The equality check below keeps this copy from drifting away from ENTITY_EXACT.
ENTITY_EXACT_PLAN = """\
EXPLAIN QUERY PLAN SELECT a.id FROM assertions a WHERE a.status = 'active'
AND (lower(a.object) = 'item17' OR lower(a.subject) = 'item17')
ORDER BY CASE WHEN lower(a.object) = 'item17' THEN 0 ELSE 1 END,
a.confidence DESC, a.id ASC LIMIT 64"""
assert " ".join(ENTITY_EXACT_PLAN.split()) == (
    "EXPLAIN QUERY PLAN " + " ".join(ENTITY_EXACT.split())
)


@pytest_asyncio.fixture
async def big_engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    """A database with a realistic number of facts and their FTS projections."""
    eng = await create_engine(tmp_path / "scale.db")
    await apply_migrations(eng)
    async with eng.begin() as conn:
        for i in range(3000):
            ev = f"e{i}"
            await conn.execute(
                text(
                    "INSERT INTO evidence_events (id, kind, source, content, occurred_at, "
                    "recorded_at) VALUES (:id, 'user_turn', 'x', 'c', "
                    "'2026-09-22T00:00:00+00:00', '2026-09-22T00:00:00+00:00')"
                ),
                {"id": ev},
            )
            await conn.execute(
                text(
                    "INSERT INTO assertions (id, subject, predicate, object, confidence, "
                    "status, source_evidence_id, created_at, updated_at) VALUES "
                    "(:id, 'user', 'likes', :o, 1.0, 'active', :ev, "
                    "'2026-09-22T00:00:00+00:00', '2026-09-22T00:00:00+00:00')"
                ),
                {"id": f"a{i}", "o": f"item{i}", "ev": ev},
            )
            await conn.execute(
                text(
                    "INSERT INTO assertion_search (assertion_id, subject, predicate, object) "
                    "VALUES (:id, :s, :p, :o)"
                ),
                {
                    "id": f"a{i}",
                    "s": preprocess_chinese("user"),
                    "p": preprocess_chinese("likes"),
                    "o": preprocess_chinese(f"item{i}"),
                },
            )
    yield eng
    await dispose_engine(eng)


async def test_entity_exact_route_uses_an_index(big_engine: AsyncEngine) -> None:
    """The literal-value route must not scan the whole assertions table.

    This is the regression guard for the fix: without the expression indexes the
    plan is "SCAN a" at any row count, and with them it is a multi-index OR.
    """
    async with big_engine.connect() as conn:
        plan = (await conn.execute(text("EXPLAIN QUERY PLAN " + ENTITY_EXACT))).all()
    # SQLite reports plans in upper case, so compare case-insensitively.
    rendered = " | ".join(str(row[-1]) for row in plan).upper()
    assert "SCAN A " not in rendered and "SCAN ASSERTIONS" not in rendered, rendered
    assert "IDX_ASSERTIONS_LOWER_OBJECT" in rendered
    assert "IDX_ASSERTIONS_LOWER_SUBJECT" in rendered


async def test_entity_exact_route_keeps_its_index_plan_at_a_larger_size(
    tmp_path: Path,
) -> None:
    """The route's PLAN must not change with the number of stored facts.

    P-339: this test used to compare wall-clock medians and assert the ratio stayed
    under 2.8x. Measured 2026-10-29 with the query IMPORTED from this module (not
    retyped), three rounds each at 300 vs 6000 rows:

        indexes present -> 0.67x, 2.30x, 3.53x     (max 3.53)
        indexes dropped -> 7.52x, 14.17x, 5.74x    (min 5.74)

    The pass side reaches 3.53x -- ABOVE the 2.8x bound -- so the assertion failed on
    noise: 2 of 5 consecutive runs that night went red (3.24x, 3.55x) with nothing
    wrong. The two populations are only ~1.6x apart and the pass side is driven by
    sub-millisecond jitter, so no threshold separates them robustly.

    This module's own docstring already said so: "Timing is deliberately NOT
    asserted ... A wall-clock assertion on a shared desktop is a flaky test, not a
    regression guard." The file had drifted from its own policy. The plan is the
    load-independent evidence, so the guard now lives there -- and it is checked at
    BOTH sizes, which the timing version never did at the small end.
    """

    async def plan_at(rows: int) -> str:
        eng = await create_engine(tmp_path / f"size-{rows}.db")
        try:
            await apply_migrations(eng)
            async with eng.begin() as conn:
                for i in range(rows):
                    await conn.execute(
                        text(
                            "INSERT INTO assertions (id, subject, predicate, object, "
                            "confidence, status, created_at, updated_at) VALUES "
                            "(:id, 'user', 'likes', :o, 1.0, 'active', "
                            "'2026-09-22T00:00:00+00:00', '2026-09-22T00:00:00+00:00')"
                        ),
                        {"id": f"a{i}", "o": f"item{i}"},
                    )
            async with eng.connect() as conn:
                plan = (
                    await conn.execute(text("EXPLAIN QUERY PLAN " + ENTITY_EXACT))
                ).all()
            return " | ".join(str(row[-1]) for row in plan).upper()
        finally:
            await dispose_engine(eng)

    small = await plan_at(300)
    large = await plan_at(6000)

    assert "SCAN A " not in small and "SCAN ASSERTIONS" not in small, small
    assert "IDX_ASSERTIONS_LOWER_OBJECT" in small, small
    assert "IDX_ASSERTIONS_LOWER_SUBJECT" in small, small
    assert small == large, (
        "the plan changed with the table size, which is what this test is for:"
        f"\n  300 rows: {small}\n 6000 rows: {large}"
    )


async def test_retrieval_still_answers_correctly_at_scale(big_engine: AsyncEngine) -> None:
    """Indexing the expression must not change which facts are returned."""
    cog = CognitionStore(big_engine)
    names = await cog.search_active("item17", limit=5)
    assert [a.object for a in names] == ["item17"]
    missing = await cog.search_active("item-does-not-exist", limit=5)
    assert missing == []
