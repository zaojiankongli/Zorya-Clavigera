"""One row per skill name is an INVARIANT the tiebreak silently depends on.

skills.py:270-275 states the invariant in prose:

    "Re-writing a skill must not accumulate rows: the file is the single source
     of truth for the skill's existence, so the row is keyed by the derived name
     and RE-POINTED instead of re-inserted. Duplicate rows would not be caught by
     capability_enabled (it counts 'any enabled'), but they would inflate
     list_capabilities and make a later set_status_by_name look like it changed
     several distinct abilities."

What the prose does NOT say is that the find-by-name queries at :302 and :429
depend on it too. Both end in `ORDER BY created_at, capability_id LIMIT 1`, where
capability_id is a random uuid -- so they are only unambiguous while at most one
row carries a given name.

Measured 2026-10-17:
  - the production path (upsert_skill_capability, via skill_files.py:280)
    re-points ONE row: 4 saves -> 1 row, same id, created=True then False.
  - register_capability() DOES plain-INSERT duplicate names (3 calls -> 3 rows),
    and two of the three can share a created_at tick (5/40 runs = 12%), at which
    point the uuid decides which row the query acts on. But register_capability
    has NO production caller, so that shape is not reachable in the product.
  - a controlled two-row experiment showed the withdrawal landing on the row the
    user edited in one uuid order and on the OTHER row when the uuids were
    swapped -- i.e. the damage follows the random id, not user intent.

So these tests lock the invariant the tiebreak relies on. If a future change
makes re-saving accumulate rows (the exact thing the docstring warns against),
the find-by-name queries become ambiguous and the failure is silent: evidence
withdrawn from a skill the user did not touch.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.capability.skills import SkillGrowthStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    engine = await create_engine(tmp_path / "skills.db")
    await apply_migrations(engine)
    yield SkillGrowthStore(engine)
    await dispose_engine(engine)


async def _rows_for(store: SkillGrowthStore, name: str) -> list[tuple]:
    async with store._engine.connect() as conn:  # noqa: SLF001 - test introspection
        return (
            await conn.execute(
                text(
                    "SELECT capability_id, created_at FROM capabilities"
                    " WHERE name = :n ORDER BY created_at, capability_id"
                ),
                {"n": name},
            )
        ).all()


@pytest.mark.asyncio
async def test_resaving_a_skill_repoints_one_row_instead_of_accumulating(
    store: SkillGrowthStore,
) -> None:
    """The documented invariant, and the tiebreak's precondition.

    Four saves incl. a changed body must leave exactly one row whose id is
    stable -- the first save creates, the rest re-point.
    """
    ids = []
    created_flags = []
    for i in range(4):
        out = await store.upsert_skill_capability(
            skill_id="demo", body_fingerprint=f"body-{i}", parameters={"n": i}
        )
        ids.append(out["capability_id"])
        created_flags.append(out["created"])

    rows = await _rows_for(store, "skill:demo")
    assert len(rows) == 1, (
        "re-saving must not accumulate rows; duplicate names would make the "
        f"find-by-name LIMIT 1 ambiguous. rows={rows}"
    )
    assert len(set(ids)) == 1, f"every save must re-point the same row: {ids}"
    assert created_flags == [True, False, False, False], created_flags


@pytest.mark.asyncio
async def test_a_second_row_with_the_same_name_is_what_makes_the_pick_arbitrary(
    store: SkillGrowthStore,
) -> None:
    """Negative control for the test above: prove the hazard is real.

    If a second same-named row with a smaller uuid exists, the find-by-name
    query selects IT rather than the row the product created -- which is why the
    one-row invariant is load-bearing and not cosmetic. Without this control the
    invariant test could pass for the wrong reason (e.g. the query matching
    nothing at all).
    """
    out = await store.upsert_skill_capability(
        skill_id="demo", body_fingerprint="body-0", parameters={"n": 0}
    )
    real = out["capability_id"]

    # A row that sorts BEFORE the real one, sharing the same tick.
    # NOTE: a real capability_id is hex, and ASCII digits sort BEFORE letters,
    # so a leading-'0' id beats any id starting with a-f. Using a word like
    # 'aaa-intruder' would NOT sort first ('a' > '6'), and the query would
    # correctly pick the real row -- which is exactly how an earlier version of
    # this control failed.
    async with store._engine.begin() as conn:  # noqa: SLF001 - test introspection
        await conn.execute(
            text(
                "INSERT INTO capabilities (capability_id, name, version, status,"
                " risk, created_at) VALUES ('00000000-intruder', 'skill:demo', '1',"
                " 'enabled', 'low', (SELECT created_at FROM capabilities"
                " WHERE capability_id = :r))"
            ),
            {"r": real},
        )

    async with store._engine.connect() as conn:  # noqa: SLF001
        picked = (
            await conn.execute(
                text(
                    "SELECT capability_id FROM capabilities WHERE name = :n"
                    " ORDER BY created_at, capability_id LIMIT 1"
                ),
                {"n": "skill:demo"},
            )
        ).first()

    assert picked[0] == "00000000-intruder", (
        "the query takes the smaller uuid on a tie, so a stray row wins -- this "
        "is the hazard the one-row invariant prevents; if this assertion fails "
        "the invariant test above is not measuring what it claims"
    )
    assert picked[0] != real, "the stray row must be the one selected, not the real row"


@pytest.mark.asyncio
async def test_the_repoint_lookup_is_decided_by_the_tiebreak_when_a_tie_exists(
    store: SkillGrowthStore,
) -> None:
    """Drive the REAL re-point through production code with two candidates.

    The previous two tests could not kill a mutation to the re-point query's
    ORDER BY, and the reason is instructive: with ONE row present, every ORDER BY
    variant returns that row, so the mutation is a no-op rather than uncovered
    code. To make the tiebreak observable the mutated statement must face two
    same-named rows.

    Here the production entry point upsert_skill_capability() runs with an
    intruder row sharing the name and the tick, whose id sorts FIRST. The
    re-point must land on the intruder -- proof the tiebreak (`id ASC`) actually
    decides, and that the one-row invariant is what keeps it harmless in normal
    operation.
    """
    out = await store.upsert_skill_capability(
        skill_id="demo", body_fingerprint="body-0", parameters={"n": 0}
    )
    real = out["capability_id"]

    # Intruder shares the name AND the tick; a leading '0' beats any hex id.
    async with store._engine.begin() as conn:  # noqa: SLF001 - test introspection
        await conn.execute(
            text(
                "INSERT INTO capabilities (capability_id, name, version, status,"
                " risk, created_at, body_fingerprint) VALUES ('00000000-intruder',"
                " 'skill:demo', '1', 'enabled', 'low', (SELECT created_at FROM"
                " capabilities WHERE capability_id = :r), 'old')"
            ),
            {"r": real},
        )

    # A body change forces the withdrawal branch, which acts on the row the
    # find-by-name lookup returns.
    await store.upsert_skill_capability(
        skill_id="demo", body_fingerprint="body-CHANGED", parameters={"n": 1}
    )

    async with store._engine.connect() as conn:  # noqa: SLF001
        statuses = dict(
            (
                await conn.execute(
                    text(
                        "SELECT capability_id, status FROM capabilities"
                        " WHERE name = 'skill:demo'"
                    )
                )
            ).all()
        )

    # The intruder is disabled by the tiebreak, NOT by its own re-save: nothing
    # in this test ever asked to change that row, and it has a different body
    # fingerprint from the one just submitted. That is the evidence the
    # find-by-name lookup selected it.
    assert statuses.get("00000000-intruder") == "disabled", (
        "the re-point must act on the row the tiebreak selects (the smaller id); "
        f"if it acted on the real row the tiebreak is being bypassed: {statuses}"
    )
    # The real row is ALSO disabled -- but by its own body change, which is the
    # documented withdrawal rule, not by the tiebreak. Asserting it stayed
    # 'enabled' would have been wrong: I checked, and the earlier version of this
    # test failed on exactly that mistaken expectation. Recorded so the reason is
    # not lost: both rows end disabled for two different causes, and only the
    # intruder's fate is decided by the uuid.
    assert statuses.get(real) == "disabled", (
        "the real row carries the changed body, so its own re-save withdraws its "
        f"evidence regardless of the tiebreak: {statuses}"
    )


@pytest.mark.asyncio
async def test_register_capability_does_allow_duplicate_names(
    store: SkillGrowthStore,
) -> None:
    """Record the API-level hole that is currently unreachable.

    register_capability() plain-INSERTs, so three calls create three same-named
    rows and the uuid tiebreak becomes live. It has no production caller today,
    which is the only reason this is not a user-visible defect -- the test pins
    the behaviour so that wiring it in later without a uniqueness guard is a
    deliberate act rather than an accident.
    """
    for _ in range(3):
        await store.register_capability(name="dup-skill")
    rows = await _rows_for(store, "dup-skill")
    assert len(rows) == 3, (
        "register_capability is expected to plain-INSERT; if it now de-duplicates, "
        "update this test and the note that it is unwired"
    )
