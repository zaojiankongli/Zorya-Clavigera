"""`retention_policies.keep_days` is enforced, and only in the ways it may be.

The column shipped with the first retention slice: it was created with a default,
selected by `apply_retention`, and then bound to an unused variable. An operator
who set it got silence, while `docs/spec/retention-capacity-v1.md` §6 asks for
exactly this ("最近窗口保留完整 trace").

These tests pin both that it now works and that it respects the retention
contract: reflections are archived (never deleted), raw evidence is never aged
out, and `keep_days = 0` disables the rule.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

OLD = "2020-01-01T00:00:00+00:00"
FUTURE = "2099-01-01T00:00:00+00:00"


@pytest.mark.parametrize(
    ("total", "max_rows", "aged", "expected"),
    [
        # No age rule: pure capacity, exactly the overflow.
        (20, 5, 0, 15),
        # Under the ceiling with nothing old: nothing to do.
        (3, 1000, 0, 0),
        # Exactly at the ceiling is not overflow.
        (5, 5, 0, 0),
        # Pure age, far under the ceiling: only the old rows go.
        (3, 1000, 2, 2),
        # Age set smaller than the capacity set: capacity wins, and crucially it
        # is NOT `overflow + aged` (which would say 95 and shed 90 recent rows).
        (100, 10, 5, 90),
        # Age set smaller than the capacity set: capacity still binds (90, not 80
        # and certainly not 90+80).
        (100, 10, 80, 90),
        # Capacity and age coincide: counted once, not twice.
        (100, 10, 90, 90),
        # Everything old and far over the ceiling: age also covers the ceiling.
        (40000, 10, 40000, 40000),
        # Everything is old and under the ceiling: keep nothing.
        (7, 100, 7, 7),
        # Degenerate ceiling of 0 keeps nothing.
        (4, 0, 0, 4),
        # Negative inputs clamp to 0 rather than subtracting a negative (which
        # would invent rows): max_rows=-1 means a 0 ceiling, aged=-5 means none.
        (4, -1, -5, 4),
    ],
)
def test_surplus_count_is_the_union_not_the_sum(
    total: int, max_rows: int, aged: int, expected: int
) -> None:
    """Pins the arrow: `overflow + aged` (double-counting the overlap) fails here."""
    from sora.cognition.reflection import _surplus_count

    assert _surplus_count(total, max_rows, aged) == expected


async def _engine(tmp_path):
    from sora.config import resolve_paths
    from sora.store import apply_migrations, create_engine

    root = tmp_path / "age"
    root.mkdir(parents=True, exist_ok=True)
    engine = await create_engine(resolve_paths(data_dir=root).ensure().db_path)
    await apply_migrations(engine)
    return engine


async def _seed(engine, *, keep_days: int, max_rows: int = 1000) -> None:
    """Seed rows around the age boundary, with capacity pressure switched off."""
    from sora.cognition.reflection import RetentionStore

    await RetentionStore(engine).ensure_defaults()
    async with engine.begin() as conn:
        for ts in (OLD, OLD, FUTURE):
            await conn.execute(
                text(
                    "INSERT INTO reflections (reflection_id, kind, text,"
                    " evidence_json, confidence, status, created_at)"
                    " VALUES (:i, 'insight', 'note', '{\"assertion_ids\": []}',"
                    " 0.6, 'active', :ts)"
                ),
                {"i": str(uuid.uuid4()), "ts": ts},
            )
        # An old row that is already closed. The age rule must not touch its
        # status: `restore_archived` only looks at 'archived', so rewriting a
        # closed row would hand it a ticket back to active (audit O6).
        await conn.execute(
            text(
                "INSERT INTO reflections (reflection_id, kind, text,"
                " evidence_json, confidence, status, created_at)"
                " VALUES (:i, 'insight', 'closed', '{\"assertion_ids\": []}',"
                " 0.6, 'invalidated', :ts)"
            ),
            {"i": str(uuid.uuid4()), "ts": OLD},
        )
        # Raw evidence is append-only, and `evidence_events` has no `created_at`
        # at all -- so this also guards the per-policy time column.
        for _ in range(2):
            await conn.execute(
                text(
                    "INSERT INTO evidence_events (id, kind, source, content,"
                    " occurred_at, recorded_at) VALUES (:i, 'probe', 'probe',"
                    " 'body', :ts, :ts)"
                ),
                {"i": str(uuid.uuid4()), "ts": OLD},
            )
        for ts in (OLD, OLD, FUTURE):
            await conn.execute(
                text(
                    "INSERT INTO memory_retrieval_traces (id, query, purpose,"
                    " candidates_json, selected_json, created_at)"
                    " VALUES (:i, 'q', 'p', '[]', '[]', :ts)"
                ),
                {"i": str(uuid.uuid4()), "ts": ts},
            )
        for name in ("reflections", "evidence", "retrieval_trace"):
            result = await conn.execute(
                text(
                    "UPDATE retention_policies SET keep_days = :k, max_rows = :m,"
                    " enabled = 1 WHERE name = :n"
                ),
                {"k": keep_days, "m": max_rows, "n": name},
            )
            # AGENTS.md: read the target back, or every later reading is suspect.
            assert result.rowcount == 1, f"policy {name} not updated"
        for name, expected in (("reflections", (max_rows, keep_days)),):
            got = (
                await conn.execute(
                    text(
                        "SELECT max_rows, keep_days FROM retention_policies"
                        " WHERE name = :n"
                    ),
                    {"n": name},
                )
            ).one()
            assert tuple(got) == expected, f"policy write did not take: {tuple(got)}"


async def _apply(engine):
    from sora.cognition.reflection import RetentionStore

    return await RetentionStore(engine).apply_retention()


async def _count(engine, sql: str) -> int:
    async with engine.connect() as conn:
        return int((await conn.execute(text(sql))).scalar_one())


async def test_keep_days_archives_old_rows_without_deleting_them(tmp_path) -> None:
    """The age rule works, and it still only *archives* user memory."""
    from sora.store import dispose_engine

    engine = await _engine(tmp_path)
    try:
        await _seed(engine, keep_days=1)
        actions = await _apply(engine)

        assert await _count(engine, "SELECT COUNT(*) FROM reflections") == 4, (
            "the age rule must not delete reflections"
        )
        assert (
            await _count(
                engine, "SELECT COUNT(*) FROM reflections WHERE status = 'active'"
            )
            == 1
        ), "only the row inside keep_days may stay active"
        assert (
            await _count(
                engine,
                "SELECT COUNT(*) FROM reflections WHERE status = 'invalidated'",
            )
            == 1
        ), "a closed row must not be rewritten"
        by_policy = {a["policy"]: a for a in actions}
        assert by_policy["reflections"]["action"] == "archive"
        assert by_policy["reflections"]["count"] == 2
    finally:
        await dispose_engine(engine)


async def test_keep_days_never_ages_out_raw_evidence(tmp_path) -> None:
    """Evidence is append-only, and the table has no `created_at` to age by.

    The row count alone is not enough to catch this: `observe` mode never
    deletes, so an age rule wrongly attached to evidence would still leave the
    rows in place and only surface in the *reported* count. (Verified: pointing
    evidence at `recorded_at` left the row count at 2 and passed a
    count-only assertion.) So the reported action is asserted too -- it must
    stay `observe_only` with count 0.
    """
    from sora.store import dispose_engine

    engine = await _engine(tmp_path)
    try:
        await _seed(engine, keep_days=1)
        actions = await _apply(engine)

        assert await _count(engine, "SELECT COUNT(*) FROM evidence_events") == 2
        evidence = {a["policy"]: a for a in actions}["evidence"]
        assert evidence["action"] == "observe_only"
        assert evidence["count"] == 0, (
            "evidence has no age rule: an age count here means one was attached"
        )
    finally:
        await dispose_engine(engine)


async def test_keep_days_trims_derived_traces(tmp_path) -> None:
    """Traces are derived diagnostics: the age rule deletes them, oldest first."""
    from sora.store import dispose_engine

    engine = await _engine(tmp_path)
    try:
        await _seed(engine, keep_days=1)
        await _apply(engine)

        async with engine.connect() as conn:
            remaining = (
                await conn.execute(
                    text(
                        "SELECT created_at FROM memory_retrieval_traces"
                        " ORDER BY created_at"
                    )
                )
            ).all()
        # Only the row inside the window survives, and it is the recent one:
        # trimming must take the oldest first, not an arbitrary row.
        assert [r[0] for r in remaining] == [FUTURE]
    finally:
        await dispose_engine(engine)


async def test_keep_days_zero_disables_the_age_rule(tmp_path) -> None:
    """0 must mean "no age rule", not "age everything out"."""
    from sora.store import dispose_engine

    engine = await _engine(tmp_path)
    try:
        await _seed(engine, keep_days=0)
        await _apply(engine)

        assert (
            await _count(
                engine, "SELECT COUNT(*) FROM reflections WHERE status = 'active'"
            )
            == 3
        )
        assert (
            await _count(engine, "SELECT COUNT(*) FROM memory_retrieval_traces") == 3
        )
    finally:
        await dispose_engine(engine)


async def test_age_rule_keeps_a_row_inside_the_window(tmp_path) -> None:
    """A row inside the window survives even when others are aged out.

    ``keep_days=30`` is chosen so the relationship is unambiguous for any run in
    this decade: 2020 is far outside 30 days, 2099 far inside it. (A "10 year"
    window would *not* work here -- 2020 is only ~6.8 years back, so it would
    legitimately survive and the test would be asserting the wrong thing.)
    """
    from sora.store import dispose_engine

    engine = await _engine(tmp_path)
    try:
        await _seed(engine, keep_days=30)
        await _apply(engine)

        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT created_at FROM reflections WHERE status = 'active'"
                        " ORDER BY created_at"
                    )
                )
            ).all()
        assert [r[0] for r in rows] == [FUTURE]
    finally:
        await dispose_engine(engine)


@pytest.mark.parametrize("days", [1, 30, 3650])
async def test_longer_window_never_ages_out_more(tmp_path, days: int) -> None:
    """A longer window never ages out *strictly more* rows than a shorter one.

    The property is a one-sided comparison, not equality: at 3650 days the 2020
    rows are legitimately inside the window and survive, so equality would fail
    for a correct implementation. What must never happen is a longer window
    keeping *fewer* rows -- which is what a flipped cutoff predicate (`>` instead
    of `<`) would produce. Both arms are measured in the same test so the
    comparison cannot drift with the calendar.
    """
    from sora.store import dispose_engine

    async def active_count(d: int) -> int:
        root = tmp_path / f"m{d}"
        root.mkdir(parents=True, exist_ok=True)
        from sora.config import resolve_paths
        from sora.store import apply_migrations, create_engine

        engine = await create_engine(resolve_paths(data_dir=root).ensure().db_path)
        await apply_migrations(engine)
        try:
            await _seed(engine, keep_days=d)
            await _apply(engine)
            return await _count(
                engine, "SELECT COUNT(*) FROM reflections WHERE status = 'active'"
            )
        finally:
            await dispose_engine(engine)

    baseline = await active_count(1)
    assert await active_count(days) >= baseline, (
        f"keep_days={days} kept fewer rows ({await active_count(days)}) than "
        f"keep_days=1 ({baseline}): the cutoff compares the wrong way"
    )
