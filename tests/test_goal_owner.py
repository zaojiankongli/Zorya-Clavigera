"""§3 owner: companion / user / shared, and the rule that never mixes them.

goals-life §3 lists ``owner companion / user / shared`` in the Goal field
block, and the sentence under the block is the product rule the column
exists for: 「用户目标、她的目标和共同目标不能混成一个待办列表」. The probe
that motivated this file:

- ``PRAGMA table_info(goals)`` -> no ``owner`` column;
- ``create_goal(..., owner=...)`` -> TypeError, no such parameter;
- therefore every goal ever stored sat in one undifferentiated pile and
  no reader could split it again.

Two mechanisms keep the lists apart: a closed vocabulary at the WRITE
(unknown owner refused, not bucketed -- a free-text owner spelled three
ways is the mixing again) and a filter at the READ (asking for ONE list
is the only way the rule can be kept). An unknown FILTER is an error, not
an empty result, because "she has no user goals" is a claim.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from sora.application.life import GOAL_OWNERS, GoalLifeStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.db import _apply_0047_goal_owner

NOW = datetime(2026, 10, 14, 7, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "goal-owner.db")
    applied = await apply_migrations(engine)
    assert "0047_goal_owner" in applied
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


def _store(engine, clock) -> GoalLifeStore:  # type: ignore[no-untyped-def]
    return GoalLifeStore(engine, clock=clock)


# --- the vocabulary -----------------------------------------------------------


def test_the_owner_vocabulary_is_section_3s_three_owners() -> None:
    """Exactly the three names §3 writes, in the order §3 writes them."""
    assert GOAL_OWNERS == ("companion", "user", "shared")


# --- the write path -----------------------------------------------------------


@pytest.mark.asyncio
async def test_a_goal_defaults_to_hers(engine, clock) -> None:
    """Every writer so far is her goal path, so companion is the default."""
    store = _store(engine, clock)
    goal = await store.create_goal(title="整理第三章", kind="activity")
    assert goal["owner"] == "companion"
    fetched = await store.get_goal(goal["goal_id"])
    assert fetched is not None and fetched["owner"] == "companion"


@pytest.mark.asyncio
async def test_every_owner_round_trips(engine, clock) -> None:
    store = _store(engine, clock)
    for owner in GOAL_OWNERS:
        goal = await store.create_goal(title=f"给 {owner}", kind="activity", owner=owner)
        fetched = await store.get_goal(goal["goal_id"])
        assert fetched is not None
        assert fetched["owner"] == owner
        listed = {g["goal_id"]: g for g in await store.list_goals(status="active")}
        assert listed[goal["goal_id"]]["owner"] == owner


@pytest.mark.asyncio
async def test_an_unknown_owner_is_refused_and_writes_nothing(engine, clock) -> None:
    """A fourth owner would park the goal where no filter looks: refused."""
    store = _store(engine, clock)
    with pytest.raises(ValueError, match="invalid goal owner"):
        await store.create_goal(title="野目标", kind="activity", owner="parent")
    assert all(g["title"] != "野目标" for g in await store.list_goals(status="active"))


# --- the separation at the READ ----------------------------------------------


@pytest.mark.asyncio
async def test_the_three_lists_never_mix(engine, clock) -> None:
    """2 companion + 1 user: each filter returns only its own list.

    §76's rule kept by a reader: one owner's list at a time, and the
    unfiltered view still counts every goal so nothing hides.
    """
    store = _store(engine, clock)
    a = await store.create_goal(title="她的甲", kind="activity")
    b = await store.create_goal(title="她的乙", kind="activity")
    u = await store.create_goal(title="用户的丙", kind="activity", owner="user")

    hers = await store.list_goals(status="active", owner="companion")
    theirs = await store.list_goals(status="active", owner="user")
    everything = await store.list_goals(status="active")

    assert {g["goal_id"] for g in hers} == {a["goal_id"], b["goal_id"]}
    assert {g["goal_id"] for g in theirs} == {u["goal_id"]}
    assert len(everything) == 3
    assert all(g["owner"] in GOAL_OWNERS for g in everything)


@pytest.mark.asyncio
async def test_an_unknown_owner_filter_is_an_error_not_an_empty_list(
    engine, clock
) -> None:
    """"No goals for owner 'parent'" would be a claim; the filter refuses."""
    store = _store(engine, clock)
    with pytest.raises(ValueError, match="invalid goal owner"):
        await store.list_goals(status="active", owner="parent")


# --- the migration ------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_migration_plants_the_column_on_a_fresh_database(engine) -> None:
    async with engine.connect() as conn:
        cols = [r[1] for r in (await conn.execute(text("PRAGMA table_info(goals)"))).all()]
    assert "owner" in cols


@pytest.mark.asyncio
async def test_the_backfill_makes_existing_rows_hers_without_clobbering(
    tmp_path: Path,
) -> None:
    """Direct call on an old-shape table: NULL -> companion, set values stay.

    The migration fn is exercised the way an upgrade sees it -- a goals
    table that has never heard of owner -- then re-run after a value is
    set, because an idempotent rewrite is the only safe shape for a
    backfill that both apply_migrations and a retry can reach.
    """
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'legacy.db'}")
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "CREATE TABLE goals (goal_id TEXT PRIMARY KEY, title TEXT, "
                "kind TEXT, status TEXT, priority REAL, created_at TEXT, "
                "updated_at TEXT, reason TEXT, parent_id TEXT)"
            )
        )
        await conn.execute(
            text(
                "INSERT INTO goals VALUES "
                "('g1','甲','activity','active',0.5,'t','t',NULL,NULL),"
                "('g2','乙','project','completed',0.5,'t','t',NULL,NULL)"
            )
        )
        await _apply_0047_goal_owner(conn)
        rows = {
            r[0]: r[1]
            for r in (
                await conn.execute(text("SELECT goal_id, owner FROM goals"))
            ).all()
        }
        assert rows == {"g1": "companion", "g2": "companion"}

        await conn.execute(
            text("UPDATE goals SET owner = 'user' WHERE goal_id = 'g2'")
        )
        await _apply_0047_goal_owner(conn)  # re-run: a set owner is not touched
        rows = {
            r[0]: r[1]
            for r in (
                await conn.execute(text("SELECT goal_id, owner FROM goals"))
            ).all()
        }
        assert rows == {"g1": "companion", "g2": "user"}
    await engine.dispose()


# --- the owners over IPC ------------------------------------------------------


@pytest.mark.asyncio
async def test_the_shell_sees_owners_and_gets_refused_on_a_bad_one(engine, clock) -> None:
    """goal.create carries owner; goal.list filters by it; bad owner -> goal_error."""
    from starlette.testclient import TestClient

    from sora.ipc import CoreContext, create_ipc_app

    token = "goal-owner-token"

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

        made = call("goal.create", {"title": "用户的计划", "kind": "project", "owner": "user"})
        assert made["type"] == "goal.state"
        assert made["payload"]["goal"]["owner"] == "user"

        default = call("goal.create", {"title": "她的计划", "kind": "project"})
        assert default["payload"]["goal"]["owner"] == "companion"

        theirs = call("goal.list", {"owner": "user"})
        titles = [g["title"] for g in theirs["payload"]["goals"]]
        assert titles == ["用户的计划"]

        refused = call("goal.create", {"title": "野目标", "kind": "project", "owner": "parent"})
        assert refused["type"] == "error"
        assert refused["payload"]["code"] == "goal_error"
        assert "owner" in refused["payload"]["message"]

        refused_list = call("goal.list", {"owner": "parent"})
        assert refused_list["type"] == "error"
        assert refused_list["payload"]["code"] == "goal_error"


# --- the structural pin -------------------------------------------------------


def test_the_write_path_validates_against_the_constant() -> None:
    """Pin the mechanism: the check must read GOAL_OWNERS, not a copy.

    A hand-written tuple inside the shape check would satisfy every
    behaviour test today and drift the day §3 gains a fourth owner -- the
    same failure mode the ladder pin refuses. The check lives in the
    shared ``_check_goal_shape`` (moved when ``propose_goal`` arrived),
    so both entries must call it and it must read the constant.
    """
    import inspect

    source = inspect.getsource(GoalLifeStore._check_goal_shape)
    assert "normalized_owner not in GOAL_OWNERS" in source, (
        "the shape check no longer reads GOAL_OWNERS; a copied "
        "vocabulary is one edit away from drift"
    )
    for entry in (GoalLifeStore.create_goal, GoalLifeStore.propose_goal):
        assert "_check_goal_shape" in inspect.getsource(entry), (
            f"{entry.__name__} bypasses the shared shape rules; "
            "duplicated checks drift apart"
        )
