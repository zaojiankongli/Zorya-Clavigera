"""§4: a goal that failed cannot be advanced back into success.

goals-life §4: 失败和放弃有原因，不能为了叙事假装完成.

A probe found ``advance_goal`` marks a goal ``done`` when its pending step
count hits zero. Two consequences, one of them undoing the previous slice:

- a goal created with no steps at all completed on its FIRST advance --
  nothing had happened;
- a goal marked ``failed`` (with a reason, because the previous slice makes
  that mandatory) was rewritten to ``done`` while KEEPING the reason, so the
  row simultaneously claimed "finished" and "could not do it".

The cause was one missing clause: of the two ``UPDATE goals`` statements,
one carried ``AND status = 'active'`` and the other did not. A guard written
in one branch and forgotten in the other does not raise -- it silently
rewrites terminal state on whichever path happens to run.

These tests pin the rule on both the behaviour and the SQL shape, because the
behaviour test alone cannot tell you which of two UPDATE statements lost its
guard next time.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.life import GoalLifeStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 13, 4, 0, tzinfo=UTC)

# States from which a goal must not be pushed forward. §4 lists blocked /
# paused / completed / failed / abandoned as exits from active.
TERMINAL_LIKE = ["failed", "abandoned", "blocked", "completed", "paused"]


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "advance.db")
    applied = await apply_migrations(engine)
    assert "0044_goal_reason" in applied
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


def _store(engine, clock) -> GoalLifeStore:  # type: ignore[no-untyped-def]
    return GoalLifeStore(engine, clock=clock)


# --- the core regression ----------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("status", TERMINAL_LIKE)
async def test_a_goal_that_left_active_is_never_pushed_again(
    engine, clock, status
) -> None:
    """§4's exits are exits. Advancing is not a way back.

    ``failed`` is the case the previous slice built: it can only be written
    with a reason, which makes the reason the only record that this goal did
    not succeed. Letting ``advance_goal`` overwrite the status while leaving
    the reason behind produces a row that contradicts itself.
    """
    store = _store(engine, clock)
    reason = "材料与设想对不上，这轮做不成" if status in ("failed", "abandoned") else None
    goal = await store.create_goal(title="不该被复活的目标", steps=["第一步", "第二步"])
    await store.set_goal_status(goal["goal_id"], status, reason=reason)
    before = await store.get_goal(goal["goal_id"])
    assert before is not None

    after = await store.advance_goal(goal["goal_id"])

    assert after is not None
    assert after["status"] == before["status"], (
        f"advance turned a {status} goal into {after['status']!r}"
    )
    assert after["reason"] == before["reason"], (
        "the reason must be neither dropped nor left contradicting the status"
    )


@pytest.mark.asyncio
async def test_advancing_a_failed_goal_does_not_consume_its_steps(
    engine, clock
) -> None:
    """The status guard alone is not enough.

    Marking the steps ``done`` would quietly rewrite a failed goal's history
    even with the status column protected -- and the next reader would see a
    failed goal whose every step was nevertheless completed.
    """
    store = _store(engine, clock)
    goal = await store.create_goal(title="失败但步骤还在", steps=["第一步", "第二步"])
    await store.set_goal_status(goal["goal_id"], "failed", reason="做不成")

    await store.advance_goal(goal["goal_id"])

    after = await store.get_goal(goal["goal_id"])
    assert after is not None
    assert [s["status"] for s in after["steps"]] == ["pending", "pending"], (
        "advancing a terminal goal must not consume its remaining plan"
    )


@pytest.mark.asyncio
async def test_a_failed_goal_never_reports_both_done_and_a_reason(engine, clock) -> None:
    """The exact shape the probe found: status=done, reason=做不成."""
    store = _store(engine, clock)
    goal = await store.create_goal(title="矛盾行", steps=["唯一一步"])
    await store.set_goal_status(goal["goal_id"], "failed", reason="做不成")

    for _ in range(3):  # repetition must not eventually get through either
        await store.advance_goal(goal["goal_id"])

    after = await store.get_goal(goal["goal_id"])
    assert after is not None
    assert after["status"] != "done"
    assert after["reason"] == "做不成"


# --- a goal with no plan cannot finish --------------------------------------


@pytest.mark.asyncio
async def test_a_goal_with_no_steps_does_not_complete_on_first_advance(
    engine, clock
) -> None:
    """Step count is a proxy for "plan left", not "achievement".

    ``create_goal(steps=None)`` produces such a goal legitimately, and the
    probe showed it became ``done`` on the first advance without anything
    having happened.
    """
    store = _store(engine, clock)
    goal = await store.create_goal(title="没有步骤的目标")
    assert goal["steps"] == []

    after = await store.advance_goal(goal["goal_id"])

    assert after is not None
    assert after["status"] == "active", (
        "a goal with no steps completed itself on the first advance"
    )


# --- the normal path is untouched -------------------------------------------


@pytest.mark.asyncio
async def test_a_two_step_goal_completes_on_its_last_step(engine, clock) -> None:
    store = _store(engine, clock)
    goal = await store.create_goal(title="两步目标", steps=["第一步", "第二步"])

    first = await store.advance_goal(goal["goal_id"])
    assert first is not None and first["status"] == "active"
    assert [s["status"] for s in first["steps"]] == ["done", "pending"]

    second = await store.advance_goal(goal["goal_id"])
    assert second is not None and second["status"] == "done"
    assert [s["status"] for s in second["steps"]] == ["done", "done"]


@pytest.mark.asyncio
async def test_advancing_an_already_done_goal_is_idempotent(engine, clock) -> None:
    store = _store(engine, clock)
    goal = await store.create_goal(title="已完成", steps=["一步"])
    await store.advance_goal(goal["goal_id"])
    done = await store.advance_goal(goal["goal_id"])
    assert done is not None and done["status"] == "done"

    again = await store.advance_goal(goal["goal_id"])
    assert again is not None and again["status"] == "done"


@pytest.mark.asyncio
async def test_an_unknown_goal_answers_none_rather_than_raising(engine, clock) -> None:
    """This method answers "what is the truth", so absence is a normal answer."""
    assert await _store(engine, clock).advance_goal("no-such-goal") is None


# --- the structural pin -----------------------------------------------------


def test_both_done_updates_carry_the_status_guard() -> None:
    """Pin the shape, not just the behaviour.

    The bug was one UPDATE with the guard and one without, and a behavioural
    test cannot say which one lost it next time. Counting the guards next to
    the writes is what makes that visible.
    """
    import inspect

    from sora.application.life import GoalLifeStore

    source = inspect.getsource(GoalLifeStore.advance_goal)
    # Scoped to the goals table: goal_steps has its own 'done' writes, and
    # counting those here would make the guard count look right for the wrong
    # reason.
    goal_writes = source.count("UPDATE goals SET status = 'done'")
    assert goal_writes == 2, (
        f"expected the two goal-completion writes, found {goal_writes}; if a "
        "third path was added it must carry the same guard"
    )
    # Every completion write is followed by the guard clause.
    assert source.count("WHERE goal_id = :g AND status = 'active'") == goal_writes, (
        "every write that sets a goal to done must be guarded by "
        "AND status = 'active'; a missing one resurrects terminal goals"
    )