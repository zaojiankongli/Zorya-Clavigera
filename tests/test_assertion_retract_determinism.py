"""The assertions tiebreak is defensive, not live -- pin that as a fact.

cognition/store.py retract_assertion() finds the active row to retire with:

    SELECT * FROM assertions
    WHERE subject=:s AND predicate=:p AND object=:o AND status='active'
    ORDER BY updated_at DESC, id ASC
    LIMIT 1

`id` is TEXT PRIMARY KEY (a uuid), so `id ASC` is lexicographic over a random
string: IF two active rows for the same fact shared an updated_at, the winner
would be arbitrary -- the same defect class as the inner_life share/hide bug,
where the directions also disagreed.

Measured 2026-10-17: the tie is NOT reachable through the product.
  - upsert_assertion() on the same fact three times -> ONE active row (it
    updates in place rather than appending).
  - the full retract cycle supersedes exactly the right row, and a later
    re-write does NOT create a second active row (retraction blocks re-learning,
    as its docstring promises).
  - the only non-unique index on the triple is (subject, predicate, status), and
    nothing enforces uniqueness -- so legacy/restored data COULD carry a tie,
    which is what the tiebreak is there for.

These tests lock the behaviour the tiebreak depends on, so that a future change
making duplicates possible is caught here rather than surfacing as a randomly
retired assertion.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.cognition.store import CognitionStore
from sora.store import apply_migrations, create_engine, dispose_engine

SUBJ, PRED, OBJ = "the user", "prefers", "tea"


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    engine = await create_engine(tmp_path / "cog.db")
    await apply_migrations(engine)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO evidence_events (id, kind, source, content,"
                " occurred_at, recorded_at) VALUES ('ev1', 'message', 'm1', 'q',"
                " '2026-06-01T12:00:00+00:00', '2026-06-01T12:00:00+00:00')"
            )
        )
    yield CognitionStore(engine)
    await dispose_engine(engine)


async def _rows(store: CognitionStore) -> list[tuple]:
    async with store._engine.connect() as conn:  # noqa: SLF001 - test introspection
        return (
            await conn.execute(
                text(
                    "SELECT id, status, updated_at FROM assertions"
                    " WHERE subject=:s AND predicate=:p AND object=:o"
                    " ORDER BY updated_at DESC, id ASC"
                ),
                {"s": SUBJ, "p": PRED, "o": OBJ},
            )
        ).all()


@pytest.mark.asyncio
async def test_writing_the_same_fact_repeatedly_keeps_one_active_row(
    store: CognitionStore,
) -> None:
    """The upsert updates in place; it does not append.

    This is what keeps retract_assertion's `LIMIT 1` unambiguous. If a future
    change made the write path append, its tiebreak would immediately start
    choosing between two rows by uuid.
    """
    for _ in range(3):
        await store.upsert_assertion(
            subject=SUBJ, predicate=PRED, object=OBJ, source_evidence_id="ev1"
        )
    rows = await _rows(store)
    assert len(rows) == 1, f"expected one row for one fact, got {len(rows)}"
    assert rows[0][1] == "active"


@pytest.mark.asyncio
async def test_retraction_retires_the_active_row_and_blocks_relearning(
    store: CognitionStore,
) -> None:
    """The query under test must retire the right row and leave no duplicate.

    Verified end to end rather than by inspecting SQL: a wrong pick here would
    retire a different assertion, and a re-write afterwards would have produced
    the second active row that makes the tiebreak ambiguous.
    """
    await store.upsert_assertion(
        subject=SUBJ, predicate=PRED, object=OBJ, source_evidence_id="ev1"
    )
    retired = await store.retract_assertion(
        subject=SUBJ, predicate=PRED, object=OBJ, source_evidence_id="ev1"
    )
    assert retired is not None, "retract must find the active row"

    rows = await _rows(store)
    assert len(rows) == 1
    assert rows[0][1] == "superseded", "the row must be retired, not duplicated"

    # Re-learning the same fact after a retraction must not create a second
    # active row (documented: retraction blocks re-learning, unlike forget).
    await store.upsert_assertion(
        subject=SUBJ, predicate=PRED, object=OBJ, source_evidence_id="ev1"
    )
    active = [r for r in await _rows(store) if r[1] == "active"]
    assert not active, (
        "a retracted fact must stay retracted; a new active row would both break "
        "that promise and give the tiebreak two candidates"
    )


@pytest.mark.asyncio
async def test_retract_picks_the_same_row_when_legacy_data_ties(
    store: CognitionStore,
) -> None:
    """A tie can only come from legacy/restored data; the pick must be stable.

    This drives the REAL `retract_assertion`, not a copy of its SQL. An earlier
    version of this test re-issued the query itself, and the mutation run showed
    why that is useless: changing the production ORDER BY (or deleting it, or
    dropping the status filter) left the test green, because the test never ran
    the production statement. A test that restates the wiring cannot protect it.

    Two active rows share one updated_at tick with ids whose uuid order is the
    OPPOSITE of the desired winner. The tiebreak is `id ASC`, so the
    lexicographically smaller id wins -- deterministic, and observable through
    which row `retract_assertion` retires.
    """
    same_tick = "2026-06-01T12:00:00+00:00"
    async with store._engine.begin() as conn:  # noqa: SLF001 - test introspection
        for rid in ("zzz-tie", "aaa-tie"):
            await conn.execute(
                text(
                    "INSERT INTO assertions (id, subject, predicate, object,"
                    " confidence, status, created_at, updated_at, revision)"
                    " VALUES (:i, :s, :p, :o, 1.0, 'active', :t, :t, 1)"
                ),
                {"i": rid, "s": SUBJ, "p": PRED, "o": OBJ, "t": same_tick},
            )

    retired = await store.retract_assertion(
        subject=SUBJ, predicate=PRED, object=OBJ, source_evidence_id="ev1"
    )
    assert retired is not None, "retract must find a row to retire"

    # Which row did the production code actually retire?
    async with store._engine.connect() as conn:  # noqa: SLF001
        rows = (
            await conn.execute(
                text(
                    "SELECT id, status FROM assertions WHERE subject=:s"
                    " ORDER BY id"
                ),
                {"s": SUBJ},
            )
        ).all()
    by_id = {r[0]: r[1] for r in rows}
    assert by_id["aaa-tie"] == "superseded", (
        "id ASC must break the tie toward the lexicographically smaller id; "
        "if this flipped, the ORDER BY changed: " + str(by_id)
    )
    assert by_id["zzz-tie"] == "active", (
        "the other tied row must be left alone: " + str(by_id)
    )


@pytest.mark.asyncio
async def test_retract_ignores_a_non_active_row_that_shares_the_fact(
    store: CognitionStore,
) -> None:
    """The status filter must be load-bearing, not decorative.

    A superseded row carrying the same (subject, predicate, object) is normal
    history. If `retract_assertion` stopped filtering on status='active', it
    would consider that history a candidate -- and because the query orders by
    updated_at DESC, a superseded row with a NEWER tick would be retired again
    instead of the live one. Seed exactly that shape.
    """
    async with store._engine.begin() as conn:  # noqa: SLF001 - test introspection
        await conn.execute(
            text(
                "INSERT INTO assertions (id, subject, predicate, object,"
                " confidence, status, created_at, updated_at, revision)"
                " VALUES ('hist-newer', :s, :p, :o, 1.0, 'superseded',"
                " '2026-01-01T00:00:00+00:00', '2099-01-01T00:00:00+00:00', 1)"
            ),
            {"s": SUBJ, "p": PRED, "o": OBJ},
        )
    await store.upsert_assertion(
        subject=SUBJ, predicate=PRED, object=OBJ, source_evidence_id="ev1"
    )

    retired = await store.retract_assertion(
        subject=SUBJ, predicate=PRED, object=OBJ, source_evidence_id="ev1"
    )
    assert retired is not None
    assert retired.id != "hist-newer", (
        "the ACTIVE row must be retired, not an already-superseded history row "
        "that merely has a newer timestamp"
    )

    async with store._engine.connect() as conn:  # noqa: SLF001
        statuses = dict(
            (
                await conn.execute(
                    text("SELECT id, status FROM assertions WHERE subject=:s"),
                    {"s": SUBJ},
                )
            ).all()
        )
    assert statuses["hist-newer"] == "superseded", (
        "untouched history must stay as it was: " + str(statuses)
    )
