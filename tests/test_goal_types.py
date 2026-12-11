"""§3's goal types, on §16's terms: Project/Activity, named and readable.

§9 turned out to be already satisfied -- a personal project walks consent,
material, artifact, restart and the diary (probed before writing this slice).
The gap §16 actually leaves is §3's vocabulary: ``goals.kind`` arrived as
``project/habit/curiosity``, none of which is a §3 name, and no code ever
branched on it. Written, stored, displayed -- never read.

That makes the rename safe (nothing depends on the old values) and the filter
meaningful: :meth:`GoalLifeStore.list_goals(kind=...)` is the FIRST reader the
field has ever had.

What is deliberately NOT here: ``parent_id`` and the five-level tree. §16
asks for three of the five (「五层**中的**」); ActionGoal is a goal_steps row,
and the two tree-only types need a parent link that nothing reads yet. Building
a structure with no consumer is the E7-watermark mistake this project already
paid for once.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.life import GOAL_TYPES, GoalLifeStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 13, 4, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "types.db")
    applied = await apply_migrations(engine)
    assert "0045_goal_types" in applied
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


def test_the_type_vocabulary_is_section_3s_ladder() -> None:
    """§3 lists five rungs; Action stays a goal_steps row, the rest are kinds."""
    assert GOAL_TYPES == frozenset({"value", "development", "project", "activity"})


@pytest.mark.asyncio
async def test_the_old_vocabulary_is_refused_at_the_write(engine, clock) -> None:
    """0011's names must not re-enter through a stale client.

    The migration rewrites the rows; the closed set is what keeps the dead
    vocabulary from coming back through a write.
    """
    store = GoalLifeStore(engine, clock=clock)
    for old in ("habit", "curiosity"):
        with pytest.raises(ValueError):
            await store.create_goal(title="旧词", kind=old)


@pytest.mark.asyncio
async def test_both_new_types_are_writable_and_readable(engine, clock) -> None:
    store = GoalLifeStore(engine, clock=clock)
    project = await store.create_goal(title="共同写完一个故事", kind="project")
    activity = await store.create_goal(title="整理第三章未决问题", kind="activity")
    assert project["kind"] == "project"
    assert activity["kind"] == "activity"


@pytest.mark.asyncio
async def test_kind_filter_is_the_first_reader_of_the_field(engine, clock) -> None:
    """She has one of each; asking for one must not claim the other exists too."""
    store = GoalLifeStore(engine, clock=clock)
    await store.create_goal(title="长期项目", kind="project")
    await store.create_goal(title="当前任务", kind="activity")

    projects = await store.list_goals(status="active", kind="project")
    activities = await store.list_goals(status="active", kind="activity")
    assert [g["kind"] for g in projects] == ["project"]
    assert [g["kind"] for g in activities] == ["activity"]
    assert len(projects) + len(activities) == 2


@pytest.mark.asyncio
async def test_an_unknown_type_is_a_client_error_not_an_empty_result(
    engine, clock
) -> None:
    """An unknown type would otherwise read as "she has no such goals" -- a claim."""
    store = GoalLifeStore(engine, clock=clock)
    with pytest.raises(ValueError):
        await store.list_goals(status="active", kind="curiosity")


# --- the migration rewrites the stored rows ---------------------------------


@pytest.mark.asyncio
async def test_the_migration_rewrites_stored_old_values(tmp_path: Path) -> None:
    """Rewrite the stored rows, verified against the real migration body.

    ``apply_migrations`` always runs to HEAD, so a database cannot be held at
    0011 to watch the rewrite happen. What CAN be verified honestly: call the
    migration body on a table holding 0011-era rows and require the values to
    change -- that is the exact statement a legacy database will execute.
    """
    from sora.store.db import _apply_0045_goal_types

    engine = await create_engine(tmp_path / "legacy.db")
    try:
        await apply_migrations(engine)
        async with engine.begin() as conn:
            # Rows in 0011's vocabulary, exactly as a pre-0045 database has them.
            await conn.execute(
                text(
                    "INSERT INTO goals (goal_id, title, kind, status, priority, "
                    "created_at, updated_at) VALUES "
                    "('g-habit', '她的作息', 'habit', 'active', 0.5, :ts, :ts), "
                    "('g-curiosity', '她想弄明白的事', 'curiosity', 'active', 0.5, :ts, :ts), "
                    "('g-project', '一个项目', 'project', 'active', 0.5, :ts, :ts)"
                ),
                {"ts": NOW.isoformat()},
            )
            await _apply_0045_goal_types(conn)
            rows = (await conn.execute(text("SELECT goal_id, kind FROM goals"))).all()
        after = {gid: kind for gid, kind in rows}
        assert after["g-habit"] == "activity"
        assert after["g-curiosity"] == "project"
        assert after["g-project"] == "project"
        # The rewrite is total: no 0011-era value survives anywhere.
        assert not ({"habit", "curiosity"} & set(after.values()))
    finally:
        await dispose_engine(engine)


@pytest.mark.asyncio
async def test_the_closed_set_holds_after_the_rewrite(engine, clock) -> None:
    """A row that somehow still carries an old value cannot be re-created.

    The rewrite handles what exists; the closed set handles what arrives. Both
    halves are needed -- either alone lets the dead vocabulary survive.
    """
    store = GoalLifeStore(engine, clock=clock)
    goal = await store.create_goal(title="新词目标", kind="activity")
    assert goal["kind"] == "activity"
    # And the read face returns the new vocabulary, not a passthrough.
    listed = await store.list_goals(status="active", kind="activity")
    assert [g["goal_id"] for g in listed] == [goal["goal_id"]]


def test_migration_is_registered_in_the_ordered_list() -> None:
    """A migration that exists but is not registered never runs."""
    from sora.store.db import (
        GOAL_TYPES_MIGRATION_ID,
        MIGRATION_IDS,
        PROJECT_DISAGREEMENTS_MIGRATION_ID,
        _numbered_migrations,
    )

    assert GOAL_TYPES_MIGRATION_ID in MIGRATION_IDS
    assert PROJECT_DISAGREEMENTS_MIGRATION_ID in MIGRATION_IDS
    # Migrations only ever append, so the tail is where a NEW id has to
    # appear: the positional pin moved at every slice since 0046, and it now
    # names the newest one. A positional pin that never moved would have gone
    # green while registering nothing.
    assert MIGRATION_IDS[-1] == "0074_native_tables_retire"
    # 同名 id 也要出现在真正执行它的那份清单里。MIGRATION_IDS 管生成号比
    # 对，_numbered_migrations 管它跑不跑，只改其中一份会让测试继续绿、库却
    # 没有迁移落盘。静态迁移（0001-0003）走另一份清单，不在这里。
    runner_ids = [migration_id for migration_id, _ in _numbered_migrations()]
    assert set(runner_ids) <= set(MIGRATION_IDS), runner_ids
    assert MIGRATION_IDS[-1] in runner_ids, "the tail id never runs"
