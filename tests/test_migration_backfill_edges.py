"""0020's data backfill: the edges are right, and now they are pinned.

11.10 asks that 旧版真实数据经新的 schema 迁移. A probe (before this file
existed) ran the real backfill over real rows and found every edge behaving
correctly -- and then found that **no test asserted any of it**:

    the ok pair backfilled: True
    missing source skipped (no crash): True
    null source skipped: True
    both same-evidence assertions backfilled: True
    no PK violation: True

The skip behaviour is a *side effect* of the JOIN, not a decision anyone
wrote down. So a later "make the backfill more complete" edit -- a LEFT JOIN,
a UNIQUE on assertion_id -- would silently change what lands in a table whose
primary key is (assertion_id, evidence_id), and nothing would go red.

These tests turn the probe's readings into pins. The shape is the same as the
probe: roll the database back to its pre-0020 shape, seed rows the way an old
build left them, migrate, read back.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.db import MEMORY_CONTINUITY_MIGRATION_ID

SEEDED_AT = datetime(2026, 1, 1, tzinfo=UTC).isoformat()


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "backfill.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


async def _roll_back_to_pre_0020(engine) -> None:
    """Drop what 0020 created and forget its id, as an old database has it.

    Deliberately NOT the same technique as the failure-rollback test (which
    injects a failure and asserts nothing landed). That one proves a *failed*
    migration leaves no trace; this one *manufactures* an old database so the
    backfill can be observed on rows that already exist.
    """
    async with engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM schema_migrations WHERE id = :i"),
            {"i": MEMORY_CONTINUITY_MIGRATION_ID},
        )
        for trigger in (
            "messages_memory_revision",
            "interaction_evidence_memory_revision",
            "care_preferences_memory_revision",
            "relationship_agreements_memory_revision",
        ):
            await conn.execute(text(f"DROP TRIGGER IF EXISTS {trigger}"))
        await conn.execute(text("DROP TABLE IF EXISTS assertion_sources"))
        await conn.execute(text("DROP TABLE IF EXISTS memory_retrieval_traces"))
        await conn.execute(text("DROP TABLE IF EXISTS memory_context_state"))


async def _seed(engine, *, source: str | None, assertion_id: str) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO assertions (id, subject, predicate, object, status, "
                "confidence, source_evidence_id, created_at, updated_at) "
                "VALUES (:id, 'user', 'likes', 'tea', 'active', 0.9, :src, :ts, :ts)"
            ),
            {"id": assertion_id, "src": source, "ts": SEEDED_AT},
        )


async def _evidence(engine, evidence_id: str) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO evidence_events (id, kind, source, content, occurred_at, "
                "recorded_at) VALUES (:id, 'user_turn', 'user', 'I like tea', :ts, :ts)"
            ),
            {"id": evidence_id, "ts": SEEDED_AT},
        )


async def _backfilled(engine) -> set[tuple[str, str]]:
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT assertion_id, evidence_id FROM assertion_sources ORDER BY 1, 2")
            )
        ).all()
    return {(str(r[0]), str(r[1])) for r in rows}


# --- the four edges the probe found -----------------------------------------


@pytest.mark.asyncio
async def test_a_real_reference_is_backfilled_with_the_assertions_own_time(
    engine,
) -> None:
    """The row's created_at is the ASSERTION's, not the migration moment.

    A backfill is not a new fact: it records a link that already existed, so
    its timestamp must be inherited. Stamping "now" would make every backfilled
    row look freshly created.
    """
    await _roll_back_to_pre_0020(engine)
    await _evidence(engine, "ev-1")
    await _seed(engine, source="ev-1", assertion_id="a-ok")

    applied = await apply_migrations(engine)
    assert MEMORY_CONTINUITY_MIGRATION_ID in applied

    async with engine.connect() as conn:
        stamped = (
            await conn.execute(
                text("SELECT created_at FROM assertion_sources WHERE assertion_id = 'a-ok'")
            )
        ).scalar_one()
    assert stamped == SEEDED_AT


@pytest.mark.asyncio
async def test_a_dangling_reference_is_skipped_rather_than_written(engine) -> None:
    """JOIN, not LEFT JOIN: a source that no longer exists produces no row.

    ``assertion_sources`` declares ``REFERENCES evidence_events(id)``, so a
    dangling row is either a constraint violation or a link to nothing. The
    JOIN is what makes this true today -- and it is a side effect, which is
    exactly why it needs a pin.
    """
    await _roll_back_to_pre_0020(engine)
    await _evidence(engine, "ev-1")
    await _seed(engine, source="ev-gone", assertion_id="a-dangling")
    await _seed(engine, source="ev-1", assertion_id="a-ok")

    await apply_migrations(engine)

    backfilled = await _backfilled(engine)
    assert ("a-ok", "ev-1") in backfilled, "the good row still lands"
    assert "a-dangling" not in {pair[0] for pair in backfilled}, (
        "a reference to a source that does not exist must not be written"
    )


@pytest.mark.asyncio
async def test_a_null_source_is_skipped(engine) -> None:
    """An assertion with no source has no link to record."""
    await _roll_back_to_pre_0020(engine)
    await _evidence(engine, "ev-1")
    await _seed(engine, source=None, assertion_id="a-null")
    await _seed(engine, source="ev-1", assertion_id="a-ok")

    await apply_migrations(engine)

    backfilled = await _backfilled(engine)
    assert ("a-ok", "ev-1") in backfilled
    assert "a-null" not in {pair[0] for pair in backfilled}


@pytest.mark.asyncio
async def test_many_assertions_may_cite_the_same_evidence(engine) -> None:
    """The primary key is (assertion_id, evidence_id) -- NOT evidence_id.

    This is the pin against a plausible-looking future change: making
    ``assertion_sources`` keyed on evidence alone would turn this table into
    "one source, one assertion", silently dropping every other assertion that
    cites the same evidence. Real data does exactly that.
    """
    await _roll_back_to_pre_0020(engine)
    await _evidence(engine, "ev-1")
    for aid in ("a-dup1", "a-dup2", "a-dup3"):
        await _seed(engine, source="ev-1", assertion_id=aid)

    await apply_migrations(engine)

    backfilled = await _backfilled(engine)
    assert backfilled == {
        ("a-dup1", "ev-1"),
        ("a-dup2", "ev-1"),
        ("a-dup3", "ev-1"),
    }, "every assertion citing that evidence is recorded, not just the first"


@pytest.mark.asyncio
async def test_the_single_row_state_table_is_seeded_exactly_once(engine) -> None:
    """``memory_context_state`` is a one-row table (CHECK id = 1).

    A second seed row would either violate that CHECK or fork the revision
    counter every consumer reads.
    """
    await _roll_back_to_pre_0020(engine)

    await apply_migrations(engine)

    async with engine.connect() as conn:
        rows = (await conn.execute(text("SELECT id, revision FROM memory_context_state"))).all()
    assert [tuple(r) for r in rows] == [(1, 0)]


# --- the migration is idempotent over the same rows --------------------------


@pytest.mark.asyncio
async def test_running_the_migration_twice_does_not_duplicate_rows(engine) -> None:
    """Re-applying must be a no-op, not a second backfill.

    The id is recorded, so a normal second call applies nothing at all. This
    pins the *recorded* path; the guard test file covers the refusal path.
    """
    await _roll_back_to_pre_0020(engine)
    await _evidence(engine, "ev-1")
    await _seed(engine, source="ev-1", assertion_id="a-ok")

    first = await apply_migrations(engine)
    assert MEMORY_CONTINUITY_MIGRATION_ID in first
    before = await _backfilled(engine)

    second = await apply_migrations(engine)
    assert second == []
    assert await _backfilled(engine) == before
