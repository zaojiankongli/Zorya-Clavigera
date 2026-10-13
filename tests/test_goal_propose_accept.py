"""§4's candidate edge, finally enterable: propose -> accept -> active.

goals-life §4 draws the machine `candidate -> accepted -> active -> …` and
lists four conditions for entering accepted. Until now NOTHING could write
``candidate``: the state sat in GOAL_STATUSES (a closed vocabulary with a
dead entry, recorded as a gap since the outcome-states slice) and the
machine effectively began at ``active``. §14 names the two missing calls,
``propose_goals`` / ``accept_goal``; §3's field block names the field the
one machine-checkable condition needs, ``success_criteria``.

Four conditions, ONE is enforceable here: 「成功条件可理解」. The other
three (allowed scope, resources, no conflict with safety/boundaries/higher
goals) are judgment the Decision module does not have yet. This file pins
the one checkable condition at the exact edge §4 places it -- refusing
vague candidates rather than pretending the other three exist.

``accepted -> active`` needs no new method: that edge is already legal
through ``set_goal_status`` (neither status is terminal), so the full
machine is propose -> accept -> set_goal_status("active").
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.life import GoalLifeStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 14, 8, 0, tzinfo=UTC)
CRITERIA = "第三章的未决问题列表被整理成一页"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "goal-propose.db")
    applied = await apply_migrations(engine)
    assert "0048_goal_success_criteria" in applied
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


def _store(engine, clock) -> GoalLifeStore:  # type: ignore[no-untyped-def]
    return GoalLifeStore(engine, clock=clock)


# --- the entry ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_proposal_enters_at_candidate_with_its_criterion(engine, clock) -> None:
    store = _store(engine, clock)
    goal = await store.propose_goal(title="提议一个故事", success_criteria=CRITERIA)
    assert goal["status"] == "candidate", "§4's machine must start at candidate"
    assert goal["success_criteria"] == CRITERIA
    assert goal["owner"] == "companion"


@pytest.mark.asyncio
async def test_a_proposal_without_a_success_criterion_is_refused(engine, clock) -> None:
    """Vague candidates would be stranded: there is no criteria-edit path."""
    store = _store(engine, clock)
    for blank in ("", "   "):
        with pytest.raises(ValueError, match="success criterion"):
            await store.propose_goal(title="模糊提议", success_criteria=blank)
    assert all(g["title"] != "模糊提议" for g in await store.list_goals(status=None))


@pytest.mark.asyncio
async def test_a_proposal_obeys_the_same_shape_rules_as_create(engine, clock) -> None:
    """Ladder + owner rules come from the shared helper, not a private copy."""
    store = _store(engine, clock)
    parent = await store.create_goal(title="当前任务", kind="activity")
    with pytest.raises(ValueError, match="ladder only descends"):
        await store.propose_goal(
            title="攀爬", kind="value", success_criteria=CRITERIA,
            parent_id=parent["goal_id"],
        )
    with pytest.raises(ValueError, match="invalid goal owner"):
        await store.propose_goal(title="野owner", success_criteria=CRITERIA, owner="parent")


# --- the gate ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_accepting_a_candidate_reaches_accepted(engine, clock) -> None:
    store = _store(engine, clock)
    goal = await store.propose_goal(title="可采纳的提议", success_criteria=CRITERIA)
    accepted = await store.accept_goal(goal["goal_id"])
    assert accepted is not None
    assert accepted["status"] == "accepted"
    assert accepted["success_criteria"] == CRITERIA


@pytest.mark.asyncio
async def test_only_a_candidate_can_be_accepted(engine, clock) -> None:
    store = _store(engine, clock)
    active = await store.create_goal(title="直建的项目", kind="project")
    with pytest.raises(ValueError, match="not candidate"):
        await store.accept_goal(active["goal_id"])

    done = await store.create_goal(title="做完的事", kind="activity")
    await store.set_goal_status(done["goal_id"], "completed")
    with pytest.raises(ValueError, match="not candidate"):
        await store.accept_goal(done["goal_id"])


@pytest.mark.asyncio
async def test_a_missing_goal_is_none_not_a_crash(engine, clock) -> None:
    """Same contract as set_goal_status: missing answers None."""
    store = _store(engine, clock)
    assert await store.accept_goal("ghost") is None


@pytest.mark.asyncio
async def test_the_gate_rechecks_the_criterion_it_promised(engine, clock) -> None:
    """Defense behind the birth requirement: NULL criteria refused at accept.

    ``propose_goal`` refuses empty criteria, so the only way to reach this
    is a direct UPDATE -- which is exactly the writer the second layer
    exists for. §4's condition is enforced at ITS edge, not only at birth.
    """
    from sqlalchemy.ext.asyncio import AsyncConnection

    store = _store(engine, clock)
    goal = await store.propose_goal(title="会被掏空的提议", success_criteria=CRITERIA)
    async with engine.begin() as conn:
        assert isinstance(conn, AsyncConnection)
        await conn.execute(
            text("UPDATE goals SET success_criteria = NULL WHERE goal_id = :g"),
            {"g": goal["goal_id"]},
        )
    with pytest.raises(ValueError, match="成功条件可理解"):
        await store.accept_goal(goal["goal_id"])
    still = await store.get_goal(goal["goal_id"])
    assert still is not None and still["status"] == "candidate"


# --- the full machine --------------------------------------------------------


@pytest.mark.asyncio
async def test_the_section_4_machine_walks_end_to_end(engine, clock) -> None:
    """propose -> accept -> set active: every edge is a legal one."""
    store = _store(engine, clock)
    goal = await store.propose_goal(title="走到 active 的提议", success_criteria=CRITERIA)
    accepted = await store.accept_goal(goal["goal_id"])
    assert accepted is not None and accepted["status"] == "accepted"
    live = await store.set_goal_status(goal["goal_id"], "active")
    assert live is not None and live["status"] == "active"
    # And the active goal is an ordinary goal from here: advance, pause, fail.
    advanced = await store.advance_goal(goal["goal_id"])
    assert advanced is not None


@pytest.mark.asyncio
async def test_a_candidate_can_still_be_declined_with_a_reason(engine, clock) -> None:
    """§4: refusing is abandoning, and abandoning needs a reason."""
    store = _store(engine, clock)
    goal = await store.propose_goal(title="会被拒绝的提议", success_criteria=CRITERIA)
    with pytest.raises(ValueError, match="requires a reason"):
        await store.set_goal_status(goal["goal_id"], "abandoned")
    declined = await store.set_goal_status(
        goal["goal_id"], "abandoned", reason="与当前精力不符"
    )
    assert declined is not None and declined["status"] == "abandoned"


# --- the read path -----------------------------------------------------------


@pytest.mark.asyncio
async def test_criteria_survive_both_read_paths(engine, clock) -> None:
    store = _store(engine, clock)
    goal = await store.propose_goal(title="可回读的提议", success_criteria=CRITERIA)
    fetched = await store.get_goal(goal["goal_id"])
    assert fetched is not None and fetched["success_criteria"] == CRITERIA
    candidates = await store.list_goals(status="candidate")
    assert [g["success_criteria"] for g in candidates] == [CRITERIA]
    # The fast path carries the field too -- honestly NULL, never asked.
    fast = await store.create_goal(title="直建", kind="activity")
    listed = {g["goal_id"]: g for g in await store.list_goals(status="active")}
    assert listed[fast["goal_id"]]["success_criteria"] is None


@pytest.mark.asyncio
async def test_the_migration_plants_the_column_on_a_fresh_database(engine) -> None:
    async with engine.connect() as conn:
        cols = [
            r[1] for r in (await conn.execute(text("PRAGMA table_info(goals)"))).all()
        ]
    assert "success_criteria" in cols


# --- the candidate edge over IPC --------------------------------------------


@pytest.mark.asyncio
async def test_the_shell_proposes_and_accepts_over_ws(engine, clock) -> None:
    from starlette.testclient import TestClient

    from sora.ipc import CoreContext, create_ipc_app

    token = "goal-propose-token"

    async def health() -> bool:
        return True

    store = _store(engine, clock)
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

        made = call(
            "goal.propose",
            {"title": "提议", "success_criteria": CRITERIA, "owner": "companion"},
        )
        assert made["type"] == "goal.state"
        assert made["payload"]["goal"]["status"] == "candidate"
        gid = made["payload"]["goal"]["goal_id"]

        accepted = call("goal.accept", {"goal_id": gid})
        assert accepted["type"] == "goal.state"
        assert accepted["payload"]["goal"]["status"] == "accepted"

        vague = call("goal.propose", {"title": "没标准的提议", "success_criteria": ""})
        assert vague["type"] == "error"
        assert vague["payload"]["code"] == "goal_error"
        assert "success criterion" in vague["payload"]["message"]

        active = await store.create_goal(title="直接建的", kind="project")
        refused = call("goal.accept", {"goal_id": active["goal_id"]})
        assert refused["type"] == "error"
        assert refused["payload"]["code"] == "goal_error"
        assert "not candidate" in refused["payload"]["message"]


# --- the structural pin ------------------------------------------------------


def test_the_candidate_edge_is_guarded_two_layers() -> None:
    """The UPDATE itself must carry the candidate guard.

    The terminal-guard slice taught this lesson: a check that exists only
    in a Python branch is one refactor away from being the only guard.
    The write-back must re-read its own condition.
    """
    import inspect

    source = inspect.getsource(GoalLifeStore.accept_goal)
    assert "AND status = 'candidate'" in source, (
        "accept_goal's UPDATE no longer re-checks status='candidate'; "
        "the entry check alone is how the advance path lost its guard"
    )
