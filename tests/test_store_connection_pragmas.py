"""The pooled connection settings must be the ones the measurements depend on.

`store/db.py` applies `_CONNECTION_PRAGMAS` to every pooled connection via a
`connect` event. Two of those are load-bearing and neither was covered:

* `cache_size=-16384`: measured 2026-10-18, a single 20000-row transaction into
  `messages` aborts at row 19960 with `unable to open database file` when the
  cache is SQLite's 2 MB default, and succeeds at 16 MB. Threshold measured
  between 8 MB and 16 MB. `scripts/loop_lag.py` does exactly that insert, so the
  `loop-lag` gate member was red until this pragma was added.
* `journal_mode=WAL`: a persistent property of the file, but asserted here
  because the pragma list is the one place that guarantees it.

This test reads the constant rather than duplicating it, then proves the values
reach a real connection -- a pragma listed in a tuple but never executed would
pass a constant-only assertion.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.db import _CONNECTION_PRAGMAS


@pytest.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "pragmas.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


def test_the_cache_is_large_enough_for_a_bulk_transaction() -> None:
    """A 2 MB cache fails a 20000-row transaction; 16 MB is the measured minimum.

    Fails if someone "tidies" the pragma away because the default looked fine on
    a machine with a smaller schema -- the abort depends on bytes per row, which
    depends on the migrated schema (97 tables / 136 indexes).
    """
    cache_pragmas = [p for p in _CONNECTION_PRAGMAS if p.startswith("PRAGMA cache_size")]
    assert cache_pragmas, "the cache_size pragma is gone; loop-lag will fail again"

    raw = cache_pragmas[0].split("=", 1)[1].strip()
    assert raw.startswith("-"), (
        f"cache_size must be negative (KB); a positive value is a PAGE COUNT and"
        f" would be far too small here: {cache_pragmas[0]}"
    )
    kb = int(raw.lstrip("-"))
    assert kb >= 16384, (
        f"cache_size is {kb} KB; measured failure at 8192 KB and success at 16384 KB"
        f" for a 20000-row single transaction"
    )


async def test_the_pragmas_reach_a_real_connection(engine: AsyncEngine) -> None:
    """The tuple is only useful if the connect event runs it.

    Asserts the effective values on a live pooled connection, which is what the
    bulk insert actually sees.
    """
    async with engine.connect() as conn:
        cache_kb = (await conn.exec_driver_sql("PRAGMA cache_size")).scalar()
        journal = (await conn.exec_driver_sql("PRAGMA journal_mode")).scalar()
        foreign_keys = (await conn.exec_driver_sql("PRAGMA foreign_keys")).scalar()

    # A negative cache_size reports back negative (KB).
    assert cache_kb is not None and int(cache_kb) <= -16384, (
        f"effective cache_size is {cache_kb}; expected <= -16384"
    )
    assert str(journal).lower() == "wal"
    assert int(foreign_keys) == 1


async def test_a_bulk_transaction_completes_on_the_migrated_schema(
    engine: AsyncEngine,
) -> None:
    """A 20000-row transaction on the real schema must finish.

    **What this test can and cannot prove.** It was written expecting to fail
    without `cache_size=-16384`, and it does NOT: with the pragma removed it
    still passes. Measured, so it is recorded rather than papered over.

    The reason is that the abort is a *memory-pressure* threshold, not a pure
    byte count: `loop_lag.py` hits it at row 19960 in a fresh process, while the
    same insert inside the pytest process completes. The cache pragma is
    therefore pinned by `test_the_cache_is_large_enough_for_a_bulk_transaction`
    (which reads the constant and DID go red when the pragma was removed), and
    this test covers the adjacent property: the migrated schema can absorb 20000
    rows in one transaction at all.

    Kept at 20000 (not fewer) because the measured threshold is row 19960 -- a
    smaller number would not even reach the interesting region on a machine
    where the pressure does present.
    """
    from sqlalchemy import text as sa_text

    rows = 20000
    payload = "内容" * 40
    insert = sa_text(
        "INSERT INTO messages (id, conversation_id, role, content, created_at,"
        " status, seq, memory_revision) VALUES"
        " (:id,'c','user',:c,:ts,'complete',0,0)"
    )
    async with engine.begin() as conn:
        for i in range(rows):
            await conn.execute(
                insert,
                {"id": f"m{i}", "c": payload, "ts": "2026-09-22T00:00:00+00:00"},
            )

    async with engine.connect() as conn:
        count = (
            await conn.execute(
                sa_text("SELECT COUNT(*) FROM messages WHERE conversation_id='c'")
            )
        ).scalar_one()
    assert count == rows, f"only {count} of {rows} rows persisted"
