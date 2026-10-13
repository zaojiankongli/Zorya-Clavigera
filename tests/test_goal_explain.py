"""§14's explain_active_goal(): the last API name with zero callers.

goals-life §14 lists nine calls. update_needs / propose_goals / accept_goal /
arbitrate_goals / plan_activity / start|pause|resume|finish_activity /
record_activity_result / build_agenda all landed in earlier slices;
``explain_active_goal()`` was the only name still living purely on paper.
Until now the shell could list goals and fetch one, but nothing answered
「她现在在忙什么，为什么是这个」-- the question the explanation exists for.

The three slices before this one are exactly its content matter: the tree
(parent_id, 0046) gives the goal a lineage, the owner column (0047) says
which list it belongs to, success_criteria (0048) says what 「done」 will
mean. This slice only COMPOSES those rows; it invents no state and calls
no model.

Selection honesty, pinned here rather than in prose:
- with a goal_id: explain that goal, whatever its status (a question about
  a finished goal is normal -- advance_goal's contract);
- without one: the top active goal under list_goals' own ordering, the
  same row ``run_goal_wait_producer`` treats as primary;
- ``active_goal_count`` rides along so 「the active goal」 is never a
  silent singleton claim when several are running.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio

from sora.application.life import GoalLifeStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 14, 9, 0, tzinfo=UTC)
CRITERIA = "第三章的初稿交给用户看一遍"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "goal-explain.db")
    applied = await apply_migrations(engine)
    assert "0048_goal_success_criteria" in applied
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


def _store(engine, clock) -> GoalLifeStore:  # type: ignore[no-untyped-def]
    return GoalLifeStore(engine, clock=clock)


@pytest.mark.asyncio
async def test_no_active_goal_explains_nothing_rather_than_raising(
    engine, clock
) -> None:
    """Quiet discipline: no goal is a null answer, not an error."""
    store = _store(engine, clock)
    assert await store.explain_active_goal() is None


@pytest.mark.asyncio
async def test_the_explanation_carries_the_goal_its_lineage_and_its_step(
    engine, clock
) -> None:
    """The three-part answer: what, why-this (tree), what-next."""
    store = _store(engine, clock)
    value = await store.create_goal(title="把书写完", kind="value")
    phase = await store.create_goal(
        title="整理第三章", kind="development", parent_id=value["goal_id"]
    )
    task = await store.create_goal(
        title="列出第三章的未决问题",
        kind="project",
        parent_id=phase["goal_id"],
        steps=["翻一遍第三章的批注", "把未决问题抄成清单"],
    )
    from sqlalchemy import text

    async with engine.begin() as conn:
        # Three actives share priority 0.5 and the fake clock's timestamp;
        # make the intended winner deterministic rather than lucky.
        await conn.execute(
            text("UPDATE goals SET priority = 0.9 WHERE goal_id = :g"),
            {"g": task["goal_id"]},
        )
    explanation = await store.explain_active_goal()
    assert explanation is not None
    assert explanation["goal"]["goal_id"] == task["goal_id"]
    # Root-first: 「因为那个方向 → 这个阶段 → 这件事」.
    assert [entry["kind"] for entry in explanation["lineage"]] == ["value", "development"]
    assert explanation["lineage"][0]["title"] == "把书写完"
    assert explanation["next_step"]["text"] == "翻一遍第三章的批注"
    # The whole tree is active: the count rides along precisely so the
    # answer never pretends this was the only running goal.
    assert explanation["active_goal_count"] == 3


@pytest.mark.asyncio
async def test_a_root_goal_explains_with_empty_lineage(engine, clock) -> None:
    store = _store(engine, clock)
    root = await store.create_goal(
        title="独自一人的根任务", kind="activity", steps=["做"]
    )
    explanation = await store.explain_active_goal(root["goal_id"])
    assert explanation is not None
    assert explanation["lineage"] == []
    assert explanation["goal"]["goal_id"] == root["goal_id"]


@pytest.mark.asyncio
async def test_a_named_goal_is_explained_whatever_its_status(
    engine, clock
) -> None:
    """A question about a finished goal is a normal thing to ask."""
    store = _store(engine, clock)
    done = await store.create_goal(title="已经做完的", kind="activity", steps=["做"])
    await store.set_goal_status(done["goal_id"], "completed")
    failed = await store.create_goal(title="失败了的", kind="activity")
    await store.set_goal_status(failed["goal_id"], "failed", reason="方向错了")
    for gid in (done["goal_id"], failed["goal_id"]):
        explanation = await store.explain_active_goal(gid)
        assert explanation is not None
        assert explanation["goal"]["goal_id"] == gid
    # The failed one still carries its reason into the explanation.
    assert explanation["goal"]["reason"] == "方向错了"


@pytest.mark.asyncio
async def test_without_a_goal_id_the_top_active_goal_wins(engine, clock) -> None:
    """Same ordering as list_goals -- the row the life loop waits on."""
    store = _store(engine, clock)
    low = await store.create_goal(title="普通优先级", kind="activity")
    high = await store.create_goal(title="高优先级", kind="activity")
    from sqlalchemy import text

    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE goals SET priority = 0.9 WHERE goal_id = :g"),
            {"g": high["goal_id"]},
        )
    explanation = await store.explain_active_goal()
    assert explanation is not None
    assert explanation["goal"]["goal_id"] == high["goal_id"]
    assert explanation["active_goal_count"] == 2
    assert low["goal_id"] != explanation["goal"]["goal_id"]


@pytest.mark.asyncio
async def test_a_missing_goal_explains_nothing(engine, clock) -> None:
    store = _store(engine, clock)
    assert await store.explain_active_goal(str(uuid4())) is None


@pytest.mark.asyncio
async def test_a_corrupt_lineage_terminates_instead_of_hanging(
    engine, clock
) -> None:
    """Insert rules make cycles unrepresentable; a manual UPDATE does not."""
    store = _store(engine, clock)
    a = await store.create_goal(title="甲", kind="activity")
    b = await store.create_goal(title="乙", kind="activity")
    from sqlalchemy import text

    async with engine.begin() as conn:
        # Hand-forge the cycle the ladder check would never allow.
        await conn.execute(
            text("UPDATE goals SET parent_id = :p WHERE goal_id = :g"),
            {"p": b["goal_id"], "g": a["goal_id"]},
        )
        await conn.execute(
            text("UPDATE goals SET parent_id = :p WHERE goal_id = :g"),
            {"p": a["goal_id"], "g": b["goal_id"]},
        )
    explanation = await store.explain_active_goal(a["goal_id"])
    assert explanation is not None
    # The walk stops at the ladder bound; no hang, no duplicate rows.
    kinds = [entry["kind"] for entry in explanation["lineage"]]
    assert len(kinds) <= 4
    ids = [entry["goal_id"] for entry in explanation["lineage"]]
    assert len(ids) == len(set(ids)), "lineage must not revisit a row"


@pytest.mark.asyncio
async def test_the_completed_step_is_not_the_next_step(engine, clock) -> None:
    store = _store(engine, clock)
    goal = await store.create_goal(
        title="两步的任务", kind="activity", steps=["第一步", "第二步"]
    )
    await store.advance_goal(goal["goal_id"])
    explanation = await store.explain_active_goal(goal["goal_id"])
    assert explanation is not None
    assert explanation["next_step"]["text"] == "第二步"


@pytest.mark.asyncio
async def test_the_shell_explains_over_ws(engine, clock) -> None:
    from starlette.testclient import TestClient

    from sora.ipc import CoreContext, create_ipc_app

    token = "goal-explain-token"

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

        quiet = call("goal.explain", {})
        assert quiet["type"] == "goal.explain"
        assert quiet["payload"]["explanation"] is None

        value = await store.create_goal(title="方向", kind="value")
        task = await store.create_goal(
            title="当前的事", kind="project", parent_id=value["goal_id"], steps=["做"]
        )
        from sqlalchemy import text

        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE goals SET priority = 0.9 WHERE goal_id = :g"),
                {"g": task["goal_id"]},
            )
        loud = call("goal.explain", {})
        assert loud["type"] == "goal.explain"
        exp = loud["payload"]["explanation"]
        assert exp["goal"]["goal_id"] == task["goal_id"]
        assert [entry["kind"] for entry in exp["lineage"]] == ["value"]

        by_id = call("goal.explain", {"goal_id": value["goal_id"]})
        assert by_id["payload"]["explanation"]["goal"]["title"] == "方向"

        missing = call("goal.explain", {"goal_id": str(uuid4())})
        assert missing["type"] == "goal.explain"
        assert missing["payload"]["explanation"] is None


def test_the_explanation_is_composed_not_invented() -> None:
    """The method must only read: no INSERT/UPDATE/DELETE in its source.

    This slice's whole claim is 「只组合已有的行」. A future edit that
    starts writing from the explain path would break it silently -- the
    behaviour tests would still pass while a read face mutated state.
    """
    import inspect

    source = inspect.getsource(GoalLifeStore.explain_active_goal)
    for mutation in ("INSERT", "UPDATE", "DELETE"):
        assert mutation not in source, (
            f"explain_active_goal contains {mutation}: it must compose "
            "existing rows, not write them"
        )
