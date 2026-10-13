"""§4: a goal that failed has a name, and every declared state is reachable.

goals-life §4 declares a state machine ending in
``blocked / paused / completed / failed / abandoned`` and then says, in one
line, the reason this file exists:

    失败和放弃有原因，不能为了叙事假装完成.

A probe found `set_goal_status` accepting only ``{active, paused, done}`` --
``blocked``, ``failed`` and ``abandoned`` all came back ``invalid status``,
and there was no column anywhere to hold a reason. So that sentence could not
be implemented at all: a goal that failed had exactly two options, leave it
active and pretend it was still moving, or delete it.

What is pinned here:

- every state §4 names is actually writable;
- ``failed`` and ``abandoned`` are refused WITHOUT a reason -- the discipline
  lives on the write, so it does not depend on a reader noticing a blank field;
- ``blocked`` does NOT require one (being blocked can be recorded before its
  cause is known; forcing a guess would fabricate one);
- a recorded reason round-trips verbatim and survives the IPC path;
- the old vocabulary still works, and the closed set did not quietly loosen.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.life import (
    GOAL_DONE_STATUS,
    GOAL_STATUSES,
    REASON_REQUIRED_STATUSES,
    GoalLifeStore,
)
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 13, 4, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "goals.db")
    applied = await apply_migrations(engine)
    assert "0044_goal_reason" in applied
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


async def _goal(engine, clock, *, title: str = "学会处理分歧"):  # type: ignore[no-untyped-def]
    return await GoalLifeStore(engine, clock=clock).create_goal(title=title)


# --- the state machine is whole ---------------------------------------------


def test_the_declared_states_are_the_section_4_states() -> None:
    assert GOAL_STATUSES == frozenset(
        {
            "candidate",
            "accepted",
            "active",
            "blocked",
            "paused",
            "completed",
            "failed",
            "abandoned",
        }
    )
    # `done` is what advance_goal writes when the last step finishes; it is
    # kept alongside §4's vocabulary rather than replacing it.
    assert GOAL_DONE_STATUS == "done"
    assert GOAL_DONE_STATUS not in GOAL_STATUSES


@pytest.mark.asyncio
@pytest.mark.parametrize("status", sorted(GOAL_STATUSES))
async def test_every_declared_state_is_reachable(engine, clock, status) -> None:
    """§4's machine is not decoration: every node on it can be entered."""
    store = GoalLifeStore(engine, clock=clock)
    goal = await _goal(engine, clock)
    reason = "材料没到位，等下一轮" if status in REASON_REQUIRED_STATUSES else None
    after = await store.set_goal_status(goal["goal_id"], status, reason=reason)
    assert after is not None
    assert after["status"] == status


@pytest.mark.asyncio
async def test_the_legacy_done_status_still_works(engine, clock) -> None:
    """Not a silent rename: advance_goal writes `done` and clients read it."""
    store = GoalLifeStore(engine, clock=clock)
    goal = await _goal(engine, clock)
    after = await store.set_goal_status(goal["goal_id"], "done")
    assert after is not None and after["status"] == "done"


@pytest.mark.asyncio
async def test_an_unknown_status_is_still_refused(engine, clock) -> None:
    """The set widened to §4's machine, not to anything."""
    store = GoalLifeStore(engine, clock=clock)
    goal = await _goal(engine, clock)
    for bogus in ("finished", "done-ish", "", "  "):
        with pytest.raises(ValueError):
            await store.set_goal_status(goal["goal_id"], bogus)


# --- the reason discipline --------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("status", sorted(REASON_REQUIRED_STATUSES))
async def test_failing_or_abandoning_without_a_reason_is_refused(
    engine, clock, status
) -> None:
    """The load-bearing rule of this slice.

    §4's 「不能为了叙事假装完成」 has exactly one place it can be enforced:
    the write. Accepting a blank reason and hoping a reader notices later is
    how the sentence became unimplementable in the first place.
    """
    store = GoalLifeStore(engine, clock=clock)
    goal = await _goal(engine, clock)
    for blank in (None, "", "   "):
        with pytest.raises(ValueError):
            await store.set_goal_status(goal["goal_id"], status, reason=blank)
    # And the row must be untouched: a refused write leaves nothing behind.
    current = await store.get_goal(goal["goal_id"])
    assert current is not None
    assert current["status"] == "active", "a refused status must not be half-applied"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", sorted(REASON_REQUIRED_STATUSES))
async def test_the_reason_round_trips_verbatim(engine, clock, status) -> None:
    """Not swallowed, not reworded, not truncated at the first sentence."""
    store = GoalLifeStore(engine, clock=clock)
    goal = await _goal(engine, clock)
    reason = "第三章的两种改法都与前文冲突；这轮先停手，等我想清楚哪条线更真"
    after = await store.set_goal_status(goal["goal_id"], status, reason=reason)
    assert after is not None
    assert after["reason"] == reason
    reread = await store.get_goal(goal["goal_id"])
    assert reread is not None and reread["reason"] == reason
    listed = await store.list_goals(status=status)
    assert [g["goal_id"] for g in listed] == [goal["goal_id"]]
    assert listed[0]["reason"] == reason


@pytest.mark.asyncio
async def test_blocked_does_not_require_a_reason(engine, clock) -> None:
    """Forcing a cause here would invent one.

    A goal can be blocked before anyone knows why. Demanding a reason at that
    moment would make the writer fill in a guess -- the same fabrication this
    slice exists to prevent, wearing a different hat.
    """
    store = GoalLifeStore(engine, clock=clock)
    goal = await _goal(engine, clock)
    after = await store.set_goal_status(goal["goal_id"], "blocked")
    assert after is not None
    assert after["status"] == "blocked"
    assert after["reason"] is None, (
        "no reason was given, so none is reported; an empty string would read "
        "as 'nothing to explain'"
    )


@pytest.mark.asyncio
async def test_blocked_may_still_record_a_reason(engine, clock) -> None:
    store = GoalLifeStore(engine, clock=clock)
    goal = await _goal(engine, clock)
    after = await store.set_goal_status(
        goal["goal_id"], "blocked", reason="在等小林确认视角"
    )
    assert after is not None and after["reason"] == "在等小林确认视角"


@pytest.mark.asyncio
async def test_a_moving_goal_reports_no_reason(engine, clock) -> None:
    """Absence of a reason is not a claim, it is just nothing to report yet."""
    goal = await _goal(engine, clock)
    assert goal["reason"] is None


@pytest.mark.asyncio
async def test_a_failed_goal_is_never_read_back_as_active(engine, clock) -> None:
    """The read face cannot undo the write.

    Pinned because "leave it active and pretend it is still moving" was the
    only alternative before this slice: if some other path could resurrect a
    failed goal, the write-side discipline would buy nothing.
    """
    store = GoalLifeStore(engine, clock=clock)
    goal = await _goal(engine, clock)
    await store.set_goal_status(goal["goal_id"], "failed", reason="材料与设想对不上")
    # Default listing only shows active goals: a failed one must not surface
    # as if it were still moving.
    assert await store.list_goals(status="active") == []
    current = await store.get_goal(goal["goal_id"])
    assert current is not None
    assert current["status"] == "failed"
    assert current["reason"] == "材料与设想对不上"


@pytest.mark.asyncio
async def test_clearing_a_reason_leaves_an_empty_column_as_null(engine, clock) -> None:
    """A whitespace-only reason is absence, and is stored as NULL."""
    store = GoalLifeStore(engine, clock=clock)
    goal = await _goal(engine, clock)
    after = await store.set_goal_status(goal["goal_id"], "blocked", reason="   ")
    assert after is not None and after["reason"] is None


# --- the same rule over IPC --------------------------------------------------


@pytest.mark.asyncio
async def test_goal_status_carries_the_reason_over_the_real_transport(
    engine, clock
) -> None:
    """Reachable through the shell, not only by calling the store.

    A discipline that only exists on one entry point is not a product
    behaviour: the shell is how a goal actually changes state.
    """
    from uuid import uuid4

    from starlette.testclient import TestClient

    from sora.ipc import CoreContext, create_ipc_app

    token = "goal-outcome-token"

    async def health() -> bool:
        return True

    store = GoalLifeStore(engine, clock=clock)
    goal = await _goal(engine, clock)
    ctx = CoreContext(
        token=token,
        data_dir=str(Path(engine.url.database or ".")),
        health_fn=health,
        goals=store,
    )
    client = TestClient(create_ipc_app(ctx))
    with client:

        def call(type_: str, payload: dict) -> dict:
            with client.websocket_connect("/ws") as ws:
                ws.send_json(
                    {
                        "v": 1,
                        "id": str(uuid4()),
                        "revision": 0,
                        "type": "auth",
                        "payload": {"token": token},
                    }
                )
                assert ws.receive_json()["type"] == "hello.ack"
                ws.send_json(
                    {
                        "v": 1,
                        "id": str(uuid4()),
                        "revision": 0,
                        "type": type_,
                        "payload": payload,
                    }
                )
                return ws.receive_json()

        refused = call(
            "goal.status", {"goal_id": goal["goal_id"], "status": "failed"}
        )
        assert refused["type"] == "error"
        assert refused["payload"]["code"] == "goal_error"
        assert "reason" in refused["payload"]["message"], (
            "the shell must be told WHICH precondition failed, not just that "
            "something did"
        )

        accepted = call(
            "goal.status",
            {
                "goal_id": goal["goal_id"],
                "status": "failed",
                "reason": "第三章两种改法都与前文冲突",
            },
        )
        assert accepted["type"] == "goal.state", accepted["payload"]
        assert accepted["payload"]["goal"]["status"] == "failed"
        assert accepted["payload"]["goal"]["reason"] == "第三章两种改法都与前文冲突"