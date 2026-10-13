"""§3: the five-layer ladder is a real tree, not a dead enum with a comment.

goals-life §3 lists Value/Development/Project/Activity/Action as a strict
hierarchy and names ``parent_id`` as the link. 0011 shipped ``kind`` as a
dead enum (0045 renamed its values) and no parent link at all -- the
comment on ``GOAL_TYPES`` recorded the gap: the two tree-only types "need
parent_id, which does not exist because nothing reads a tree yet". The
probe that motivated this file:

- ``kind="value"`` / ``kind="development"`` -> REFUSED
  (``invalid goal type ... expected one of ['activity', 'project']``);
- ``create_goal(..., parent_id=...)`` -> TypeError, no such parameter;
- ``PRAGMA table_info(goals)`` -> no ``parent_id`` column.

The design collapses three structural rules into one comparison: a
child's ladder rank must be strictly BELOW its parent's. Value can then
only be a root, a chain is at most four rows, and a cycle would need an
upward edge at insert time -- which this check refuses. There is no
depth counter and no cycle detector because there cannot be a violation
for them to catch.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio

from sora.application.life import GOAL_TYPE_LADDER, GOAL_TYPES, GoalLifeStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 14, 6, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "goal-tree.db")
    applied = await apply_migrations(engine)
    assert "0046_goal_parent" in applied
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


def _store(engine, clock) -> GoalLifeStore:  # type: ignore[no-untyped-def]
    return GoalLifeStore(engine, clock=clock)


# --- the vocabulary -----------------------------------------------------------


def test_the_ladder_is_section_3s_hierarchy() -> None:
    """§3's five types, with Action kept where §16 put it: a step, not a goal."""
    assert GOAL_TYPE_LADDER == ("value", "development", "project", "activity")
    assert GOAL_TYPES == frozenset(GOAL_TYPE_LADDER)
    assert "action" not in GOAL_TYPES  # an ActionGoal is a goal_steps row


# --- the tree rules -----------------------------------------------------------


@pytest.mark.asyncio
async def test_each_type_hangs_under_the_next_lower_one(engine, clock) -> None:
    store = _store(engine, clock)
    parent = await store.create_goal(title="成为能共同成长的伙伴", kind="value")
    assert parent["parent_id"] is None, "a value goal is a root by the ladder"
    node = parent
    for kind, title in (
        ("development", "学会更好处理分歧"),
        ("project", "共同写完一个故事"),
        ("activity", "整理第三章未决问题"),
    ):
        node = await store.create_goal(title=title, kind=kind, parent_id=node["goal_id"])
        assert node["parent_id"] is not None
    # The full chain is four rows deep and links upward step by step.
    leaf = node
    assert leaf["kind"] == "activity"
    up = await store.get_goal(leaf["parent_id"])
    assert up is not None and up["kind"] == "project"
    up = await store.get_goal(up["parent_id"])
    assert up is not None and up["kind"] == "development"
    up = await store.get_goal(up["parent_id"])
    assert up is not None and up["kind"] == "value" and up["parent_id"] is None


@pytest.mark.asyncio
async def test_a_child_may_skip_a_ladder_step(engine, clock) -> None:
    """A project under a value goal skips development -- allowed.

    §3 shows the strict ladder, but nothing says every layer must be
    instantiated. Skipping is descending; the check forbids climbing,
    not skipping.
    """
    store = _store(engine, clock)
    value = await store.create_goal(title="方向", kind="value")
    project = await store.create_goal(title="成果", kind="project", parent_id=value["goal_id"])
    assert project["parent_id"] == value["goal_id"]


@pytest.mark.parametrize(
    ("child_kind", "parent_kind"),
    [
        ("value", "project"),  # climb: nothing ranks above value
        ("project", "activity"),  # climb
        ("project", "project"),  # sideways: same rank is not descending
        ("development", "development"),
    ],
)
@pytest.mark.asyncio
async def test_the_ladder_only_descends(engine, clock, child_kind, parent_kind) -> None:
    store = _store(engine, clock)
    parent = await store.create_goal(title="父", kind=parent_kind)
    with pytest.raises(ValueError, match="ladder only descends"):
        await store.create_goal(
            title="子", kind=child_kind, parent_id=parent["goal_id"]
        )
    # Nothing was created behind the refusal.
    assert all(g["title"] != "子" for g in await store.list_goals(status="active"))


@pytest.mark.asyncio
async def test_a_parent_that_does_not_exist_is_refused(engine, clock) -> None:
    store = _store(engine, clock)
    with pytest.raises(ValueError, match="parent goal not found"):
        await store.create_goal(title="挂空", kind="project", parent_id="ghost")


@pytest.mark.asyncio
async def test_the_chain_is_capped_at_the_four_goal_layers(engine, clock) -> None:
    store = _store(engine, clock)
    node = await store.create_goal(title="root", kind="value")
    for i in range(3):
        node = await store.create_goal(
            title=f"level-{i}", kind=GOAL_TYPE_LADDER[i + 1], parent_id=node["goal_id"]
        )
    with pytest.raises(ValueError, match="ladder only descends"):
        await store.create_goal(title="fifth", kind="activity", parent_id=node["goal_id"])


# --- the read path ------------------------------------------------------------


@pytest.mark.asyncio
async def test_parent_id_surfaces_on_both_read_paths(engine, clock) -> None:
    store = _store(engine, clock)
    parent = await store.create_goal(title="方向", kind="value")
    child = await store.create_goal(title="成果", kind="project", parent_id=parent["goal_id"])
    fetched = await store.get_goal(child["goal_id"])
    assert fetched is not None
    assert fetched["parent_id"] == parent["goal_id"]
    listed = {g["goal_id"]: g for g in await store.list_goals(status="active")}
    assert listed[child["goal_id"]]["parent_id"] == parent["goal_id"]
    assert listed[parent["goal_id"]]["parent_id"] is None


@pytest.mark.asyncio
async def test_the_migration_plants_the_column_on_a_fresh_database(engine) -> None:
    from sqlalchemy import text

    async with engine.connect() as conn:
        cols = [r[1] for r in (await conn.execute(text("PRAGMA table_info(goals)"))).all()]
    assert "parent_id" in cols


# --- the tree over IPC --------------------------------------------------------


@pytest.mark.asyncio
async def test_the_shell_builds_and_is_refused_on_the_tree(engine, clock) -> None:
    """goal.create carries parent_id; a refused edge explains itself."""
    from starlette.testclient import TestClient

    from sora.ipc import CoreContext, create_ipc_app

    token = "goal-tree-token"

    async def health() -> bool:
        return True

    store = _store(engine, clock)
    parent = await store.create_goal(title="方向", kind="value")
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
            "goal.create",
            {"title": "共同写完一个故事", "kind": "project", "parent_id": parent["goal_id"]},
        )
        assert made["type"] == "goal.state"
        assert made["payload"]["goal"]["parent_id"] == parent["goal_id"]

        refused = call(
            "goal.create",
            {"title": "倒挂", "kind": "value", "parent_id": parent["goal_id"]},
        )
        assert refused["type"] == "error"
        assert refused["payload"]["code"] == "goal_error"
        assert "ladder" in refused["payload"]["message"]


# --- the structural pin -------------------------------------------------------


def test_the_ladder_check_is_derived_from_the_ordered_tuple() -> None:
    """Pin the mechanism, not a copy of the ranks.

    A hand-written rank dict (value:0, ...) would satisfy every behaviour
    test today and drift the day §3 gains a layer -- the same failure
    mode the terminal-guard pin learned to refuse. ``GOAL_TYPE_LADDER`` is
    the single ordered source; both comparisons must read it. The check
    moved into the shared ``_check_goal_shape`` when ``propose_goal``
    arrived (the pin moved with it), and both create-shaped entries must
    still call that helper.
    """
    import inspect

    source = inspect.getsource(GoalLifeStore._check_goal_shape)
    assert source.count("GOAL_TYPE_LADDER.index") == 2, (
        "_check_goal_shape's tree check no longer derives both ranks from "
        "GOAL_TYPE_LADDER; a copied rank table is one edit away from drift"
    )
    for entry in (GoalLifeStore.create_goal, GoalLifeStore.propose_goal):
        assert "_check_goal_shape" in inspect.getsource(entry), (
            f"{entry.__name__} bypasses the shared shape rules; "
            "duplicated checks drift apart"
        )
