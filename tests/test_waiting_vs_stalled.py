"""§17 criterion 2: waiting on the USER is not stalled (goals-life §10/§17).

A fourteen-day probe found the row discipline already correct and one thing
wrong beside it: a step with ``waiting_on='user'`` was returned by
``stalled_next_steps``, so the producer announced "her next step has waited
three days" about a step that was waiting for the user -- and that candidate
kind is the ONLY one the autonomy executor will act on, so a decision reserved
for the user became a trigger for her to act on her own.

That is §10's 「不替用户决定」 failing quietly, in a place where the ledger
looks fine. These tests pin the distinction at both ends: the query excludes
it, and the reason line tells the truth when some *other* party is the reason.

What is pinned here:

- a step waiting on the user never becomes a stall candidate, no matter how
  long it waits;
- waiting on somebody ELSE still counts as stalled, and the reason says who
  -- excluding "user" must not quietly exclude everything;
- ``proposed``/``ready`` steps are untouched;
- the two SQL branches share one fragment, so the rule cannot depend on
  whether the caller passed an owner filter.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.activity import WAITING_ON_USER, ActivityStore
from sora.application.life import InitiativeStore
from sora.application.life_loop import (
    DEFAULT_NEXT_STEP_IDLE,
    NEXT_STEP_STALLED_KIND,
    _stall_reason,
    run_life_producers,
)
from sora.cognition.store import CognitionStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

# Fixed epoch on purpose: every claim below is about a *duration*, and the rows
# this file ages are back-dated to it (see ``_step``), so nothing here reads the
# wall clock. An earlier version let ``set_next_step`` stamp the row with real
# time while these assertions advanced a fake clock -- the end-to-end test was
# then armed for exactly ``idle + 1 day`` after START (cutoff 2026-10-14T04:00Z
# vs a row stamped 04:04Z => "not stalled" => no candidate). Green at 10:46 in
# one session, red at 12:05 in the next, no code change in between.
START = datetime(2026, 10, 13, 4, 0, tzinfo=UTC)  # 12:00 at UTC+8
TWO_WEEKS = timedelta(days=14)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "waiting.db")
    applied = await apply_migrations(engine)
    assert "0027_project_source_propagation" in applied or applied
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(START)


async def _project(engine, *, owner: str, title: str = "共同项目"):  # type: ignore[no-untyped-def]
    activity = ActivityStore(engine)
    if owner == "companion":
        await activity.record_companion_consent("grant")
    project = await activity.create_story(title=title, owner=owner)
    src = await CognitionStore(engine).append_evidence(content="下一步来源", source="test")
    return activity, str(project["project_id"]), src


async def _step(activity, pid, src, *, status: str, waiting_on: str | None):  # type: ignore[no-untyped-def]
    step = await activity.set_next_step(
        pid,
        text_content="用户选择第二章视角",
        status=status,
        waiting_on=waiting_on,
        source_evidence_id=src,
    )
    # Age the row onto the synthetic epoch. ``stalled_next_steps`` compares
    # ``ns.updated_at`` against an injected ``now``, but ``set_next_step``
    # stamps ``_utc_now()`` -- so without this the assertion depends on the
    # machine's wall clock, and the whole file becomes a calendar bomb.
    # Same move as ``test_activity_autonomy._seed_stalled_candidate``.
    async with activity._engine.begin() as conn:  # noqa: SLF001 - test setup
        await conn.execute(
            text(
                "UPDATE project_next_steps SET updated_at = :at "
                "WHERE next_step_id = :sid"
            ),
            {"at": START.isoformat(), "sid": str(step["next_step_id"])},
        )
    return step


# --- the epoch these assertions run on --------------------------------------


@pytest.mark.asyncio
async def test_the_seeded_row_carries_the_fake_epoch_not_the_wall_clock(engine) -> None:
    """Guard for the guard: the age assertions must not read the machine clock.

    Every stall query here compares ``ns.updated_at`` against an injected
    ``now``. If ``_step`` stops back-dating, nothing fails *today* -- the file
    just goes red on whatever day real time walks past ``START + idle`` (it did,
    2026-10-14T04:04Z, with no code change anywhere). So pin the row's stamp
    directly: if this goes red the file is a calendar bomb again, long before a
    behaviour assertion does.
    """
    activity, pid, src = await _project(engine, owner="companion")
    step = await _step(activity, pid, src, status="waiting", waiting_on="小林")
    async with engine.connect() as conn:
        stamped = (
            await conn.execute(
                text("SELECT updated_at FROM project_next_steps WHERE next_step_id = :sid"),
                {"sid": str(step["next_step_id"])},
            )
        ).scalar_one()
    assert stamped == START.isoformat(), (
        "the seeded step must be aged onto the fake epoch; a wall-clock stamp "
        f"({stamped}) makes every idle assertion here expire with the calendar"
    )


# --- the core regression ----------------------------------------------------


@pytest.mark.asyncio
async def test_a_step_waiting_on_the_user_is_never_a_stall(engine, clock) -> None:
    """Two weeks later it is still waiting -- and still NOT stalled.

    §17 criterion 2 asks that the waiting state survive two weeks. It does,
    and this also pins that surviving it did not turn it into a stall.
    """
    activity, pid, src = await _project(engine, owner="companion")
    step = await _step(activity, pid, src, status="waiting", waiting_on=WAITING_ON_USER)
    assert step["status"] == "waiting"

    later = clock.now() + TWO_WEEKS
    stalls = await activity.stalled_next_steps(
        now=later.isoformat(), idle_for=DEFAULT_NEXT_STEP_IDLE, owner="companion"
    )
    assert [s["next_step_id"] for s in stalls] == [], (
        "a step waiting on the user is not stalled; her pausing there is the "
        "correct behaviour, not a stall"
    )

    after = await activity.get_project(pid)
    assert after["next_step"]["status"] == "waiting"
    assert after["next_step"]["waiting_on"] == WAITING_ON_USER


@pytest.mark.asyncio
async def test_fourteen_days_of_heartbeats_produce_no_candidate(engine, clock) -> None:
    """End-to-end: the autonomy trigger never arms for a user decision.

    A companion-owned project is the one path that reaches the autonomous
    executor, so that is where this has to be pinned.
    """
    activity, pid, src = await _project(engine, owner="companion")
    await _step(activity, pid, src, status="waiting", waiting_on=WAITING_ON_USER)
    initiatives = InitiativeStore(engine)

    for _ in range(14):
        clock.advance(days=1)
        await run_life_producers(now=clock.now(), initiatives=initiatives, activity=activity)

    async with engine.connect() as conn:
        count = (
            await conn.execute(
                text("SELECT COUNT(*) FROM initiative_candidates WHERE kind = :k"),
                {"k": NEXT_STEP_STALLED_KIND},
            )
        ).scalar_one()
    assert count == 0, "fourteen days of waiting on the user armed the executor"


# --- not over-correcting ----------------------------------------------------


@pytest.mark.asyncio
async def test_waiting_on_someone_else_is_still_a_stall(engine, clock) -> None:
    """Only the user is excluded -- §10 names the user, so only the user."""
    activity, pid, src = await _project(engine, owner="companion")
    step = await _step(activity, pid, src, status="waiting", waiting_on="小林")
    later = clock.now() + TWO_WEEKS
    stalls = await activity.stalled_next_steps(
        now=later.isoformat(), idle_for=DEFAULT_NEXT_STEP_IDLE, owner="companion"
    )
    assert str(step["next_step_id"]) in {str(s["next_step_id"]) for s in stalls}


@pytest.mark.asyncio
async def test_a_ready_step_is_still_a_stall(engine, clock) -> None:
    """A step nobody is waiting on has always been stallable; keep it that way."""
    activity, pid, src = await _project(engine, owner="companion")
    step = await _step(activity, pid, src, status="ready", waiting_on=None)
    later = clock.now() + TWO_WEEKS
    stalls = await activity.stalled_next_steps(
        now=later.isoformat(), idle_for=DEFAULT_NEXT_STEP_IDLE, owner="companion"
    )
    assert str(step["next_step_id"]) in {str(s["next_step_id"]) for s in stalls}


@pytest.mark.asyncio
async def test_a_fresh_step_is_not_a_stall(engine, clock) -> None:
    """The idle window still means something."""
    activity, pid, src = await _project(engine, owner="companion")
    await _step(activity, pid, src, status="waiting", waiting_on="小林")
    stalls = await activity.stalled_next_steps(
        now=clock.now().isoformat(), idle_for=DEFAULT_NEXT_STEP_IDLE, owner="companion"
    )
    assert stalls == []


# --- the rule cannot depend on the caller -----------------------------------


@pytest.mark.asyncio
async def test_both_query_branches_agree_on_the_user_waiting_case(engine, clock) -> None:
    """The owner-filtered and unfiltered paths must not disagree.

    The two SQL bodies used to differ only by the owner clause, so a rule
    added to one and not the other would make "is this stalled?" depend on
    which caller asked.
    """
    activity, pid, src = await _project(engine, owner="companion")
    await _step(activity, pid, src, status="waiting", waiting_on=WAITING_ON_USER)
    later = clock.now() + TWO_WEEKS
    filtered = await activity.stalled_next_steps(
        now=later.isoformat(), idle_for=DEFAULT_NEXT_STEP_IDLE, owner="companion"
    )
    unfiltered = await activity.stalled_next_steps(
        now=later.isoformat(), idle_for=DEFAULT_NEXT_STEP_IDLE
    )
    assert filtered == unfiltered == []


def test_the_shared_sql_fragment_exists_once() -> None:
    """Both branches must compose the same fragment, not restate the rule."""
    import inspect

    from sora.application import activity as mod

    source = inspect.getsource(mod.ActivityStore.stalled_next_steps)
    assert source.count("_NOT_WAITING_ON_USER") == 2, (
        "one composition per SQL branch; if a branch stopped using it, the "
        "two queries would drift and the caller would decide the rule"
    )
    # And the rule itself lives in exactly one place.
    assert mod._NOT_WAITING_ON_USER.count("waiting_on = 'user'") == 1


# --- the reason line tells the truth ----------------------------------------


def test_the_reason_names_who_is_being_waited_on() -> None:
    """A candidate that reaches the panel must not misattribute the wait."""
    on_someone = _stall_reason(
        title="她的长篇", text="t", waiting_on="小林", idle_days=3
    )
    assert "3 天" in on_someone
    assert "小林" in on_someone, (
        "the line says 'her step waited 3 days'; without the party it reads "
        "as if she were sitting on it"
    )
    on_nobody = _stall_reason(title="她的长篇", text="t", waiting_on=None, idle_days=3)
    assert "3 天" in on_nobody
    assert "在等" not in on_nobody


@pytest.mark.asyncio
async def test_the_stall_candidate_carries_the_waiting_party(engine, clock) -> None:
    """End-to-end wording, not just the helper."""
    activity, pid, src = await _project(engine, owner="companion")
    await _step(activity, pid, src, status="waiting", waiting_on="小林")
    initiatives = InitiativeStore(engine)
    clock.advance(days=DEFAULT_NEXT_STEP_IDLE.days + 1)
    report = await run_life_producers(
        now=clock.now(), initiatives=initiatives, activity=activity
    )
    stalled = [c for c in report.candidates if c.get("kind") == NEXT_STEP_STALLED_KIND]
    assert stalled, "a step waiting on a third party should still surface"
    assert "小林" in str(stalled[0].get("reason"))