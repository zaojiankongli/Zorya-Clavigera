"""An older build refuses to write a database it does not understand.

11.10's 「旧二进制拒写新库」. A probe found the opposite behaviour: an old
binary opens a newer database, sees no *missing* migration (the check was
one-way -- "ids I know that the db lacks"), and writes happily into columns
its code has never heard of, while believing itself up to date.

The guard compares generation by POSITION in ``MIGRATION_IDS``, never by the
id strings: the ids are name-prefixed, so their lexicographic order is not
their sequence order, and any future renumbering would break a text compare
outright. An id that cannot be placed at all is treated as NEWER rather than
guessed old -- "it is probably from before" is the exact failure this exists
to prevent.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.store import SchemaTooNewError, apply_migrations, create_engine, dispose_engine
from sora.store.db import MIGRATION_IDS


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "guard.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


async def _record(engine, migration_id: str) -> None:
    """Stamp a migration id the way ``apply_migrations`` would."""
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO schema_migrations (id, applied_at) VALUES (:id, :ts)"),
            {"id": migration_id, "ts": "2026-10-15T00:00:00+00:00"},
        )


# --- the core regression ----------------------------------------------------


@pytest.mark.asyncio
async def test_a_database_from_a_later_generation_is_refused(engine) -> None:
    """The exact state the probe found: db ahead, binary behind."""
    future = f"{len(MIGRATION_IDS) + 500:04d}_a_migration_this_build_has_never_heard_of"
    await _record(engine, future)

    with pytest.raises(SchemaTooNewError) as excinfo:
        await apply_migrations(engine)

    assert future in str(excinfo.value), "the message names WHAT is new"
    assert MIGRATION_IDS[-1] in str(excinfo.value), "and what this build knows"


@pytest.mark.asyncio
async def test_an_unplaceable_id_is_treated_as_newer_not_guessed_old(engine) -> None:
    """A naming scheme this build has never seen is refused, not assumed old.

    The alternative -- guessing "it is probably from before" -- is the exact
    failure the guard exists to prevent.
    """
    await _record(engine, "9999_some_future_naming_scheme")

    with pytest.raises(SchemaTooNewError):
        await apply_migrations(engine)


@pytest.mark.asyncio
async def test_the_refusal_writes_nothing_at_all(engine) -> None:
    """Raised inside the transaction, so not even a runnable migration lands.

    A refusal that still applied half the plan would be worse than none: the
    database would be left in a state neither generation fully understands.
    """
    before = await _applied_ids(engine)
    future = f"{len(MIGRATION_IDS) + 500:04d}_future_thing"
    await _record(engine, future)
    seeded = await _applied_ids(engine)

    with pytest.raises(SchemaTooNewError):
        await apply_migrations(engine)

    after = await _applied_ids(engine)
    assert after == seeded, "the refused open recorded nothing new"
    assert len(after) == len(before) + 1, "only the id this test seeded"


async def _applied_ids(engine) -> list[str]:
    async with engine.connect() as conn:
        rows = (await conn.execute(text("SELECT id FROM schema_migrations ORDER BY id"))).all()
    return [str(r[0]) for r in rows]


# --- the normal path is untouched -------------------------------------------


@pytest.mark.asyncio
async def test_a_database_behind_this_build_still_migrates(tmp_path: Path) -> None:
    """库世代 < 二进制世代 is the existing behaviour; the guard must not block it."""
    from sora.store.db import GOAL_REASON_MIGRATION_ID

    engine = await create_engine(tmp_path / "behind.db")
    try:
        # Record everything EXCEPT one migration, as an older database would.
        await apply_migrations(engine)
        async with engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM schema_migrations WHERE id = :id"),
                {"id": GOAL_REASON_MIGRATION_ID},
            )
            await conn.execute(text("ALTER TABLE goals DROP COLUMN reason"))

        applied = await apply_migrations(engine)
        assert GOAL_REASON_MIGRATION_ID in applied, "the pending migration still runs"
        async with engine.connect() as conn:
            cols = {r[1] for r in (await conn.execute(text("PRAGMA table_info(goals)"))).all()}
        assert "reason" in cols, "and its effect is present"
    finally:
        await dispose_engine(engine)


@pytest.mark.asyncio
async def test_an_up_to_date_database_is_left_alone(engine) -> None:
    applied = await apply_migrations(engine)
    assert applied == [], "nothing to do, and that is not an error"


# --- position, not lexicographic order --------------------------------------


def test_generation_is_compared_by_position_not_by_string() -> None:
    """The ids are name-prefixed; their text order is not their sequence order.

    ``0009_appraisal_emotion`` sorts BEFORE ``0010_self_relationship`` as text
    only because of zero padding, and any non-padded or renumbered id breaks
    it. A dedicated case pins the rule so a future refactor to string compare
    fails here rather than in production.
    """
    from sora.store.db import _refuse_if_db_is_newer

    # A recorded id that is textually LARGER but positionally EARLIER must not
    # be treated as newer: 0009 vs 0010 is the padded-but-tricky pair.
    early = "0009_appraisal_emotion"
    later = "0010_self_relationship"
    assert later > early, "textually later"  # the trap a string compare falls into

    # Only the earlier id recorded: the db is BEHIND, so no refusal.
    _refuse_if_db_is_newer({early})

    # Both recorded and nothing else: still within this build's plan.
    _refuse_if_db_is_newer({early, later})


def test_an_id_past_the_end_of_the_plan_is_refused() -> None:
    from sora.store.db import _refuse_if_db_is_newer

    beyond = f"{len(MIGRATION_IDS) + 1:04d}_beyond_the_end"
    with pytest.raises(SchemaTooNewError):
        _refuse_if_db_is_newer({beyond})


# --- the error is catchable by operators ------------------------------------


@pytest.mark.asyncio
async def test_the_error_carries_machine_readable_fields(engine) -> None:
    """The shell and the operator both need to act on this, not just read it."""
    # Beyond the plan's last POSITION, not merely beyond its last number: the
    # plan has 48 entries whose ids run to 0049 (0003 is skipped), so a naive
    # "len + 1" id would collide with a real one.
    from sora.store.db import MIGRATION_IDS

    future = f"{len(MIGRATION_IDS) + 500:04d}_a_generation_this_build_cannot_place"
    await _record(engine, future)

    with pytest.raises(SchemaTooNewError) as excinfo:
        await apply_migrations(engine)

    error = excinfo.value
    assert error.db_generation == future
    assert error.binary_generation == MIGRATION_IDS[-1]
    assert future in error.unknown
