"""记忆架构 §13：前瞻记忆负责未来，错过时机不许假装准时执行过。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio

from sora.cognition.prospective import ProspectiveStore
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    engine = await create_engine(tmp_path / "prospective.db")
    await apply_migrations(engine)
    yield ProspectiveStore(engine)
    await dispose_engine(engine)


async def test_a_cue_and_an_action_are_both_required(store: ProspectiveStore) -> None:
    """意图要有「什么时候想起」与「要做什么」，缺一个就不成立。"""

    import pytest

    with pytest.raises(ValueError, match="intention requires a cue and an action"):
        await store.remember(cue="  ", action="继续写故事")
    with pytest.raises(ValueError, match="intention requires a cue and an action"):
        await store.remember(cue="明晚", action="")


async def test_a_cue_match_returns_the_open_intention(store: ProspectiveStore) -> None:
    """事件触发：用户提到那件事时，还站着的意图被取出来。"""

    await store.remember(
        cue="面试", action="问他面试结果", now=NOW.isoformat()
    )
    matches = await store.propose(cue="今天面试怎么样", now=NOW.isoformat())
    assert len(matches) == 1
    assert matches[0]["action"] == "问他面试结果"


async def test_a_missed_due_time_expires_instead_of_pretending(store: ProspectiveStore) -> None:
    """错过时机记为过期，不是补一次「准时执行」。"""

    await store.remember(
        cue="明晚",
        action="继续写故事",
        due_at=(NOW + timedelta(days=1)).isoformat(),
        now=NOW.isoformat(),
    )
    later = (NOW + timedelta(days=3)).isoformat()
    matches = await store.propose(cue="明晚继续吗", now=later)
    assert matches == []


async def test_a_forgotten_source_cancels_the_intention(store: ProspectiveStore) -> None:
    """来源被遗忘后，那条意图不再被取出。"""

    from sqlalchemy import text

    stored = await store.remember(
        cue="面试",
        action="问他结果",
        source_evidence_id="evidence-1",
        now=NOW.isoformat(),
    )
    async with store._engine.begin() as conn:  # noqa: SLF001 - 墓碑由遗忘路径写
        await conn.execute(
            text(
                "INSERT INTO memory_tombstones (target_type, target_id, reason, created_at) "
                "VALUES (:t, :id, :r, :ts)"
            ),
            {"t": "evidence", "id": "evidence-1", "r": "user_forget", "ts": NOW.isoformat()},
        )
    matches = await store.propose(cue="今天面试怎么样", now=NOW.isoformat())
    assert matches == []
    assert stored["action"] == "问他结果"
