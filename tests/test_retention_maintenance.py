"""Retention and database-maintenance behaviour (retention spec §6 and §8).

These lock in the two pieces the polish pass added after measuring growth:

* diagnostic trace tables are bounded by a retention policy instead of growing
  for the life of the installation;
* the WAL is checkpointed and planner statistics refreshed on startup.

Nothing here deletes user memory: raw evidence stays observe-only and
reflections are archived by status, never removed.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.reflection import RetentionStore
from sora.store import apply_migrations, create_engine, dispose_engine, maintain_database


@pytest_asyncio.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    eng = await create_engine(tmp_path / "retention.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


def _recent_instants(count: int) -> list[str]:
    """Ascending UTC instants, all recent relative to the run.

    These used to be a fixed 2026-09-22 date, which sat inside the 30-day
    default window exactly until 2026-10-22 -- the morning the suite began
    measuring the AGE rule instead of the capacity rule these tests exist for
    (20 seeded rows aged past keep_days, so the surplus was 20 rather than the
    15 the ceiling implies). A retention test that quietly rots with the
    calendar is a test that will be read as a product regression later.
    """

    start = datetime.now(UTC) - timedelta(seconds=count + 60)
    return [(start + timedelta(seconds=i)).isoformat() for i in range(count)]


async def _seed_traces(engine: AsyncEngine, count: int) -> None:
    instants = _recent_instants(count)
    async with engine.begin() as conn:
        for i in range(count):
            ts = instants[i]
            await conn.execute(
                text(
                    "INSERT INTO memory_retrieval_traces "
                    "(id, query, purpose, candidates_json, selected_json, created_at) "
                    "VALUES (:id, :q, 'answer', '[]', '[]', :ts)"
                ),
                {"id": f"t{i:02d}", "q": f"q{i}", "ts": ts},
            )
            await conn.execute(
                text(
                    "INSERT INTO commit_traces "
                    "(id, revision, owner, evidence_json, change_json, created_at) "
                    "VALUES (:id, :rev, 'memory', '[]', '{}', :ts)"
                ),
                {"id": f"c{i:02d}", "rev": i, "ts": ts},
            )


async def test_default_policies_cover_trace_tables(engine: AsyncEngine) -> None:
    """A fresh install gets a bounded policy for both diagnostic trace tables."""
    await RetentionStore(engine).ensure_defaults()
    async with engine.connect() as conn:
        names = set(
            (
                await conn.execute(text("SELECT name FROM retention_policies"))
            ).scalars().all()
        )
    assert {"evidence", "reflections", "retrieval_trace", "commit_trace"} <= names


async def test_trace_tables_are_trimmed_to_the_newest_rows(engine: AsyncEngine) -> None:
    """Overflow deletes the oldest diagnostics and keeps the recent window."""
    store = RetentionStore(engine)
    await store.ensure_defaults()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE retention_policies SET max_rows = 5 "
                "WHERE name IN ('retrieval_trace', 'commit_trace')"
            )
        )
    await _seed_traces(engine, 20)

    actions = {a["policy"]: a for a in await store.apply_retention()}
    assert actions["retrieval_trace"]["action"] == "trim"
    assert actions["retrieval_trace"]["count"] == 15
    assert actions["commit_trace"]["count"] == 15

    async with engine.connect() as conn:
        retrieval = (
            await conn.execute(text("SELECT COUNT(*) FROM memory_retrieval_traces"))
        ).scalar_one()
        commit = (await conn.execute(text("SELECT COUNT(*) FROM commit_traces"))).scalar_one()
        oldest = (
            await conn.execute(
                text("SELECT id FROM memory_retrieval_traces ORDER BY created_at LIMIT 1")
            )
        ).scalar_one()
    assert retrieval == 5
    assert commit == 5
    # The window keeps the newest rows, so the oldest survivor is t15.
    assert oldest == "t15"


async def test_trim_handles_a_backlog_larger_than_the_parameter_limit(
    engine: AsyncEngine,
) -> None:
    """A backlog over SQLITE_MAX_VARIABLE_NUMBER must still trim.

    The first implementation deleted through an expanding IN list. SQLite caps
    that at SQLITE_MAX_VARIABLE_NUMBER (32766 in this build), so a large backlog
    would raise and abort the whole retention run. The delete now uses a LIMITed
    subquery, which has no such ceiling.
    """
    store = RetentionStore(engine)
    await store.ensure_defaults()
    limit = 40000
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE retention_policies SET max_rows = 10 "
                "WHERE name = 'retrieval_trace'"
            )
        )
        instants = _recent_instants(limit)
        for i in range(limit):
            # Realistic ISO timestamps, strictly increasing and all inside the
            # 30-day default window. The previous fixture used a bare zero-padded
            # counter ("00000000") as a sort key, which is not a timestamp: every
            # row compared as `past keep_days`, so once the age rule was enforced
            # the whole table was legitimately aged out and this test measured the
            # age rule instead of the parameter-limit ceiling it exists for. (The
            # `created_at` ordering under test is unchanged -- these still sort
            # oldest-first.) They are now relative to the run, for the same
            # reason the fixed date in _seed_traces had to go.
            ts = instants[i]
            await conn.execute(
                text(
                    "INSERT INTO memory_retrieval_traces "
                    "(id, query, purpose, candidates_json, selected_json, created_at) "
                    "VALUES (:id, :q, 'answer', '[]', '[]', :ts)"
                ),
                {"id": f"t{i:06d}", "q": "q", "ts": ts},
            )

    actions = {a["policy"]: a for a in await store.apply_retention()}
    assert actions["retrieval_trace"]["count"] == limit - 10
    async with engine.connect() as conn:
        remaining = (
            await conn.execute(text("SELECT COUNT(*) FROM memory_retrieval_traces"))
        ).scalar_one()
        newest = (
            await conn.execute(
                text("SELECT id FROM memory_retrieval_traces ORDER BY created_at DESC LIMIT 1")
            )
        ).scalar_one()
    assert remaining == 10
    assert newest == f"t{limit - 1:06d}"


async def test_raw_evidence_is_never_deleted_by_retention(engine: AsyncEngine) -> None:
    """Evidence is an append-only ledger: the policy reports, it does not delete."""
    store = RetentionStore(engine)
    await store.ensure_defaults()
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE retention_policies SET max_rows = 2 WHERE name = 'evidence'")
        )
        for i in range(10):
            await conn.execute(
                text(
                    "INSERT INTO evidence_events "
                    "(id, kind, source, content, occurred_at, recorded_at) "
                    "VALUES (:id, 'user_turn', 'test', 'x', :ts, :ts)"
                ),
                {"id": f"e{i}", "ts": f"2026-09-22T00:00:{i:02d}+00:00"},
            )

    actions = {a["policy"]: a for a in await store.apply_retention()}
    assert actions["evidence"]["action"] == "observe_only"
    async with engine.connect() as conn:
        remaining = (
            await conn.execute(text("SELECT COUNT(*) FROM evidence_events"))
        ).scalar_one()
    assert remaining == 10


async def test_reflections_are_archived_not_deleted(engine: AsyncEngine) -> None:
    """Overflow marks reflections archived; the row and its text survive."""
    store = RetentionStore(engine)
    await store.ensure_defaults()
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE retention_policies SET max_rows = 2 WHERE name = 'reflections'")
        )
        for i in range(5):
            await conn.execute(
                text(
                    "INSERT INTO reflections "
                    "(reflection_id, kind, text, confidence, status, created_at) "
                    "VALUES (:id, 'insight', :t, 0.5, 'active', :ts)"
                ),
                {"id": f"r{i}", "t": f"note {i}", "ts": f"2026-09-22T00:00:{i:02d}+00:00"},
            )

    actions = {a["policy"]: a for a in await store.apply_retention()}
    assert actions["reflections"]["action"] == "archive"
    async with engine.connect() as conn:
        total = (await conn.execute(text("SELECT COUNT(*) FROM reflections"))).scalar_one()
        archived = (
            await conn.execute(
                text("SELECT COUNT(*) FROM reflections WHERE status = 'archived'")
            )
        ).scalar_one()
    assert total == 5, "archiving must not remove the row"
    assert archived == 3


async def test_maintain_database_checkpoints_and_optimizes(engine: AsyncEngine) -> None:
    """Startup maintenance runs both pragmas and reports what it did."""
    result = await maintain_database(engine)
    assert result["optimize"] == 1
    assert result["checkpointed_pages"] >= 0


async def test_maintenance_degrades_instead_of_blocking_under_contention(
    tmp_path: Path,
) -> None:
    """A held write transaction must not make startup maintenance hang or raise.

    wal_checkpoint(TRUNCATE) needs exclusive access. With the pooled 5 s busy
    timeout it stalled the caller for ~11 s; with the short maintenance budget it
    skips and returns. This asserts both halves: it returns, and it reports the
    skip rather than pretending it succeeded.

    Re-measured 2026-10-18 by mechanically transforming this test's own source
    (raise the bound, print the value it already computes) and running it in a
    fresh subprocess, so nothing was retyped and no module was cached:

        short budget present -> 0.71, 0.72, 0.71 s
        `busy_timeout=250` line removed -> 11.06, 11.05, 11.06 s

    Both figures in the paragraph above are therefore accurate, and the 3.0 s
    bound has room on both sides: 4.2x above the passing case, 3.7x below the
    regressed one. The bound is doing real work -- it is not decorative.
    """
    import time

    path = tmp_path / "contended.db"
    engine = await create_engine(path)
    await apply_migrations(engine)
    holder = await create_engine(path)
    try:
        conn = await holder.connect()
        await conn.execute(text("BEGIN IMMEDIATE"))
        await conn.execute(
            text(
                "INSERT INTO messages (id, conversation_id, role, content, created_at) "
                "VALUES ('m1', 'c1', 'user', 'hi', '2026-09-22T00:00:00+00:00')"
            )
        )
        started = time.perf_counter()
        result = await maintain_database(engine)
        elapsed = time.perf_counter() - started
        await conn.rollback()
        await conn.close()

        assert elapsed < 3.0, f"maintenance blocked for {elapsed:.1f}s under contention"
        assert result["skipped"] >= 1, result
    finally:
        await dispose_engine(holder)
        await dispose_engine(engine)


async def test_wal_is_active_and_synchronous_is_normal(engine: AsyncEngine) -> None:
    """synchronous=NORMAL is only safe under WAL, so the pairing must hold.

    SQLite documents NORMAL as corruption-safe under WAL but not under the
    rollback-journal modes; this asserts the precondition rather than trusting it.
    """
    async with engine.connect() as conn:
        journal_mode = (await conn.execute(text("PRAGMA journal_mode"))).scalar_one()
        synchronous = (await conn.execute(text("PRAGMA synchronous"))).scalar_one()
        foreign_keys = (await conn.execute(text("PRAGMA foreign_keys"))).scalar_one()
        busy_timeout = (await conn.execute(text("PRAGMA busy_timeout"))).scalar_one()
    assert str(journal_mode).lower() == "wal"
    assert int(synchronous) == 1, "synchronous must be NORMAL (1) under WAL"
    assert int(foreign_keys) == 1
    assert int(busy_timeout) == 5000
