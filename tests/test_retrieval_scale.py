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


async def test_entity_exact_route_does_not_degrade_between_sizes(tmp_path: Path) -> None:
    """The route's cost must not grow with the number of stored facts.

    Compares the same statement on a small and a large table in one process and
    asserts the ratio stays bounded, which is the property that actually matters.
    A loose bound is used on purpose: the point is to catch an O(n) regression,
    not to pin a millisecond figure on a shared machine.
    """
    import statistics
    import time

    async def measure(rows: int) -> float:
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
                for _ in range(5):
                    await conn.execute(text(ENTITY_EXACT))
                samples = []
                for _ in range(30):
                    started = time.perf_counter()
                    await conn.execute(text(ENTITY_EXACT))
                    samples.append(time.perf_counter() - started)
            return statistics.median(samples)
        finally:
            await dispose_engine(eng)

    small = await measure(300)
    large = await measure(6000)
    # Threshold, and the negative control that justifies it.
    #
    # Originally recorded here: "indexes present -> 2.38x, indexes dropped ->
    # 3.99x", from which 2.8x was chosen. Re-measured 2026-10-18 against this
    # test's own query (imported, not retyped, so there is no drift), four rounds
    # each:
    #     indexes present -> 0.86, 0.96, 0.94, 0.90   (max 0.96)
    #     indexes dropped -> 5.27, 7.34, 6.89, 6.90   (min 5.27)
    # The stale 2.38x is what misled a review of this file into thinking the
    # bound was tight; it is not. The claim is still true and holds with room to
    # spare, on both sides:
    #     pass side: 0.96 vs 2.8  -> ~2.9x headroom before noise could fail it
    #     fail side: 5.27 vs 2.8  -> ~1.9x margin, so a lost index cannot slip by
    # Only the recorded numbers were wrong, not the guard. Left as a dated pair
    # rather than replacing the old figure outright: the old one may have been
    # true for an earlier query shape, and erasing it would hide that the
    # measurement has moved.
    assert large < small * 2.8, (
        f"300 facts={small * 1000:.3f} ms, 6000 facts={large * 1000:.3f} ms "
        f"(ratio {large / small:.2f}x; expected well under 2.8x when indexed)"
    )


async def test_retrieval_still_answers_correctly_at_scale(big_engine: AsyncEngine) -> None:
    """Indexing the expression must not change which facts are returned."""
    cog = CognitionStore(big_engine)
    names = await cog.search_active("item17", limit=5)
    assert [a.object for a in names] == ["item17"]
    missing = await cog.search_active("item-does-not-exist", limit=5)
    assert missing == []
