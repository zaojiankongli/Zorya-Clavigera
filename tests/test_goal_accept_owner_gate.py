"""§13's red line, for the first time in code: she cannot accept for the user.

goals-life §13 lists four things she may do and four she may not. The second
「不能」 is 「自行接受用户的高风险目标」. The semantic entry for 「接受」 is
§14's ``accept_goal(candidate)`` (the 0048 slice wired it) -- and until now
it read only ``status, success_criteria``. Owner was never looked at: a
candidate with owner='user' or 'shared' crossed the gate exactly like her
own. 0047 made owner the boundary between three lists (§3 「不能混成一个
待办列表」) and ``propose_goal`` legally accepts owner='user' (recording a
goal on the user's behalf is fine); whatever else follows, acceptance is
not hers to give.

There is no risk model to grade 「高风险」 by, so the enforced rule is the
conservative reading: user AND shared candidates are all refused at this
gate. The refusal message quotes the red line and says exactly what was
checked -- it does not pretend a risk tier was consulted.

Two layers, same lesson as the terminal guard and the candidate edge: an
entry check that reads owner, AND an UPDATE that only fires while the row
still says candidate AND still says owner='companion'. No path updates
owner today (0047 writes it once at INSERT/backfill); the second layer is
for the path that does not exist yet, by construction.
"""

from __future__ import annotations

import inspect
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.life import GoalLifeStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 14, 10, 0, tzinfo=UTC)
CRITERIA = "用户确认第三章提纲后才动笔"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "goal-accept-owner.db")
    applied = await apply_migrations(engine)
    assert "0048_goal_success_criteria" in applied
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


def _store(engine, clock) -> GoalLifeStore:  # type: ignore[no-untyped-def]
    return GoalLifeStore(engine, clock=clock)


async def _status_of(engine, goal_id: str) -> str | None:  # type: ignore[no-untyped-def]
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT status FROM goals WHERE goal_id = :g"),
                {"g": goal_id},
            )
        ).first()
    return str(row[0]) if row else None


# --- the red line ------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_users_goal_is_not_hers_to_accept(engine, clock) -> None:
    store = _store(engine, clock)
    candidate = await store.propose_goal(
        title="用户的项目", success_criteria=CRITERIA, owner="user"
    )
    with pytest.raises(ValueError, match="§13"):
        await store.accept_goal(candidate["goal_id"])
    assert (
        await _status_of(engine, candidate["goal_id"])
    ) == "candidate", "a refused acceptance must not move the row"


@pytest.mark.asyncio
async def test_a_shared_candidate_is_equally_not_hers_to_accept(
    engine, clock
) -> None:
    """§10: shared decisions wait for the user; she does not decide alone."""
    store = _store(engine, clock)
    candidate = await store.propose_goal(
        title="共同的项目", success_criteria=CRITERIA, owner="shared"
    )
    with pytest.raises(ValueError, match="shared"):
        await store.accept_goal(candidate["goal_id"])
    assert await _status_of(engine, candidate["goal_id"]) == "candidate"


@pytest.mark.asyncio
async def test_her_own_candidate_still_crosses_the_gate(engine, clock) -> None:
    """The red line narrows WHO may accept, not the §4 gate itself."""
    store = _store(engine, clock)
    candidate = await store.propose_goal(title="她的提案", success_criteria=CRITERIA)
    accepted = await store.accept_goal(candidate["goal_id"])
    assert accepted is not None
    assert accepted["status"] == "accepted"
    assert accepted["success_criteria"] == CRITERIA


@pytest.mark.asyncio
async def test_the_refusal_names_the_owner_and_the_red_line(engine, clock) -> None:
    """The shell forwards the store's message verbatim as goal_error."""
    store = _store(engine, clock)
    candidate = await store.propose_goal(
        title="用户的另一个项目", success_criteria=CRITERIA, owner="user"
    )
    with pytest.raises(ValueError) as excinfo:
        await store.accept_goal(candidate["goal_id"])
    message = str(excinfo.value)
    assert "user" in message, "the refusal must name the owner it found"
    assert "§13" in message


@pytest.mark.asyncio
async def test_status_is_reported_before_owner(engine, clock) -> None:
    """'Not a candidate' is the more basic fact, whatever the owner."""
    store = _store(engine, clock)
    goal = await store.create_goal(title="用户的活跃目标", owner="user")
    with pytest.raises(ValueError, match="not candidate"):
        await store.accept_goal(goal["goal_id"])


@pytest.mark.asyncio
async def test_a_missing_goal_still_answers_none(engine, clock) -> None:
    store = _store(engine, clock)
    assert await store.accept_goal(str(uuid4())) is None


@pytest.mark.asyncio
async def test_the_criteria_check_still_sits_behind_the_owner_gate(
    engine, clock
) -> None:
    """0048's gate is unchanged for her own candidates (order: owner, then criteria)."""
    store = _store(engine, clock)
    candidate = await store.propose_goal(title="她的空标准提案", success_criteria=CRITERIA)
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE goals SET success_criteria = NULL WHERE goal_id = :g"),
            {"g": candidate["goal_id"]},
        )
    with pytest.raises(ValueError, match="success criterion"):
        await store.accept_goal(candidate["goal_id"])
    assert await _status_of(engine, candidate["goal_id"]) == "candidate"


@pytest.mark.asyncio
async def test_the_shell_cannot_accept_a_users_goal_over_ws(engine, clock) -> None:
    from starlette.testclient import TestClient

    from sora.ipc import CoreContext, create_ipc_app

    token = "goal-owner-gate-token"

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

        refused = call(
            "goal.accept",
            {"goal_id": "g-missing"},
        )
        assert refused["type"] == "error"
        assert refused["payload"]["code"] == "goal_error"

        candidate = await store.propose_goal(
            title="用户的目标走正门", success_criteria=CRITERIA, owner="user"
        )
        refused = call("goal.accept", {"goal_id": candidate["goal_id"]})
        assert refused["type"] == "error"
        assert refused["payload"]["code"] == "goal_error"
        assert "§13" in str(refused["payload"].get("message", ""))
        assert (
            await _status_of(engine, candidate["goal_id"])
        ) == "candidate", "the wire must not smuggle an acceptance past §13"


# --- the second layer is pinned, not assumed ---------------------------------


def test_the_update_carries_the_owner_guard() -> None:
    source = inspect.getsource(GoalLifeStore.accept_goal)
    assert "AND owner = 'companion'" in source, (
        "entry check alone is how the advance path lost its guard: the UPDATE "
        "must only fire while the row is still companion's candidate"
    )
