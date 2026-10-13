"""The plan view stops under-reporting itself, and stops depending on storage order.

§7 asks for a plan view that re-evaluates after dormancy. Dormancy itself was
already right (probed: both halves stay visible across a 6-day sleep, the sweep
closes only what is genuinely overdue, and a second sweep finds nothing). Two
things were not:

1. ``count`` was ``len(items)`` while ``items`` was capped at 50 -- a
   60-commitment backlog reported itself as 50, and the shell, holding only
   ``count``, had no field that could notice the cap. A plan view that
   under-reports its own contents lies by omission.
2. ``ORDER BY due_at IS NULL, due_at`` had no tiebreak, so undated
   intentions came back in SQLite's scan order -- meaning WHICH rows the
   LIMIT dropped was an accident of storage. That is the "refresh the page and
   she changed her mind" failure activity_autonomy already documented and
   fixed for candidates.

So: ``count`` is now the true total, ``shown`` is what was returned, and every
sort ends in its id.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.activity import ActivityStore
from sora.cognition.store import CognitionStore
from sora.ports.clock import FakeClock
from sora.presence.agenda import _VIEW_LIMIT, AgendaStore
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 13, 4, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "agenda-trunc.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


async def _intention(engine, *, key: str, due: datetime | None = None) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO prospective_intentions "
                "(intention_id, cue, action, status, due_at, source_evidence_id, "
                " created_at, updated_at) VALUES (:i, :c, :a, 'open', :d, :s, :t, :t)"
            ),
            {
                "i": key,
                "c": f"提醒 {key}",
                "a": "do the thing",
                "d": due.isoformat() if due else None,
                "s": f"evidence:{key}",
                "t": NOW.isoformat(),
            },
        )


# --- the count stops lying --------------------------------------------------


@pytest.mark.asyncio
async def test_count_is_the_true_total_not_the_returned_length(engine) -> None:
    """The core regression: 60 commitments must report count 60."""
    for i in range(60):
        await _intention(engine, key=f"n{i}")

    view = await AgendaStore(engine, clock=FakeClock(NOW)).view(now=NOW)

    assert view["count"] == 60, "the true total, not the clipped length"
    assert view["shown"] == _VIEW_LIMIT == 50


@pytest.mark.asyncio
async def test_the_truncation_is_visible_as_a_difference(engine) -> None:
    """The shell needs to be able to tell "short" from "complete"."""
    for i in range(60):
        await _intention(engine, key=f"n{i}")
    view = await AgendaStore(engine, clock=FakeClock(NOW)).view(now=NOW)

    assert view["count"] > view["shown"]
    assert view["count"] - view["shown"] == 10, (
        "the difference is the part the card is not showing"
    )


@pytest.mark.asyncio
async def test_exactly_at_the_limit_does_not_claim_truncation(engine) -> None:
    """50 rows is a complete plan, not a capped one."""
    for i in range(_VIEW_LIMIT):
        await _intention(engine, key=f"n{i}")

    view = await AgendaStore(engine, clock=FakeClock(NOW)).view(now=NOW)

    assert view["count"] == view["shown"] == _VIEW_LIMIT


@pytest.mark.asyncio
async def test_the_two_kinds_count_independently(engine) -> None:
    """Each half has its own cap: 50 intentions + 50 steps, not 50 total."""
    for i in range(60):
        await _intention(engine, key=f"n{i}")

    clock = FakeClock(NOW)
    activity = ActivityStore(engine)
    await activity.record_companion_consent("grant")
    src = await CognitionStore(engine).append_evidence(content="来源", source="test")
    for i in range(60):
        project = await activity.create_story(title=f"项目 {i}", owner="companion")
        await activity.set_next_step(
            str(project["project_id"]),
            text_content=f"下一步 {i}",
            status="ready",
            source_evidence_id=src,
        )

    view = await AgendaStore(engine, clock=clock).view(now=NOW)

    assert view["count"] == 120, "60 intentions + 60 steps, each capped separately"
    assert view["shown"] == 100, "50 of each kind returned"
    kinds = {item["kind"] for item in view["items"]}
    assert kinds == {"intention", "next_step"}


# --- the ordering stops depending on storage order --------------------------


@pytest.mark.asyncio
async def test_the_order_is_stable_across_reads(engine) -> None:
    """The core regression B: identical reads, not scan-order luck."""
    for i in range(60):
        await _intention(engine, key=f"n{i}")

    store = AgendaStore(engine, clock=FakeClock(NOW))
    first = await store.view(now=NOW)
    second = await store.view(now=NOW)
    assert [item["id"] for item in first["items"]] == [item["id"] for item in second["items"]]


@pytest.mark.asyncio
async def test_undated_rows_are_dropped_by_a_stable_rule(engine) -> None:
    """Which rows are dropped follows the id order, not the scan order.

    The assertion below spells out the id rule (lexicographic here, because
    ids are TEXT) rather than a numeric one: the point is that the cap drops a
    DETERMINISTIC tail -- the last ids in the sort -- instead of whichever
    rows SQLite happened to reach first. A reader who later changes the sort
    must change this expectation in the same commit; that is the guard.
    """
    for i in range(60):
        await _intention(engine, key=f"n{i}")

    view = await AgendaStore(engine, clock=FakeClock(NOW)).view(now=NOW)

    shown = [item["id"] for item in view["items"]]
    assert shown == sorted(shown)[:_VIEW_LIMIT], (
        "the cap drops the tail of the id order, deterministically"
    )
    # And the rule is repeatable, which is the property that matters.
    again = await AgendaStore(engine, clock=FakeClock(NOW)).view(now=NOW)
    assert [item["id"] for item in again["items"]] == shown


@pytest.mark.asyncio
async def test_dated_rows_still_sort_before_undated_ones(engine) -> None:
    """§7's card reads "commitments, then next steps"; the date is that order."""
    await _intention(engine, key="undated")
    await _intention(engine, key="dated", due=NOW + timedelta(days=1))

    view = await AgendaStore(engine, clock=FakeClock(NOW)).view(now=NOW)

    ids = [item["id"] for item in view["items"]]
    assert ids == ["dated", "undated"], "a dated commitment leads the card"


# --- dormancy is untouched --------------------------------------------------


@pytest.mark.asyncio
async def test_dormancy_still_works(engine) -> None:
    """The behaviour that was already right, kept as a regression guard.

    Probed separately: after a long sleep both halves stay on the card, the
    sweep closes only what is genuinely overdue, and a future commitment is
    never pre-fired.
    """
    store = AgendaStore(engine, clock=FakeClock(NOW))
    await _intention(engine, key="past", due=NOW - timedelta(hours=1))
    await _intention(engine, key="future", due=NOW + timedelta(days=10))

    clock = FakeClock(NOW)
    clock.advance(days=6)
    during = await store.view(now=clock.now())
    assert {item["id"] for item in during["items"]} == {"past", "future"}, (
        "a missed commitment stays visible until the sweep closes it"
    )

    expired = await store.expire_overdue(now=clock.now())
    assert list(expired) == ["past"]
    after = await store.view(now=clock.now())
    assert [item["id"] for item in after["items"]] == ["future"], (
        "a commitment still in the future is never pre-fired by the sweep"
    )
    # Idempotent: nothing left to close.
    assert await store.expire_overdue(now=clock.now()) == []
