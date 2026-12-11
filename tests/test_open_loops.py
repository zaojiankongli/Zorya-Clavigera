from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio

from sora.cognition.prospective import ProspectiveStore
from sora.ports.clock import FakeClock
from sora.runtime.contributors import open_loops
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 11, 20, 14, 0).astimezone(UTC)


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    engine = await create_engine(tmp_path / "open-loops.db")
    await apply_migrations(engine)
    yield ProspectiveStore(engine, clock=FakeClock(NOW)), engine
    await dispose_engine(engine)


@pytest.mark.asyncio
async def test_an_open_commitment_is_offered_with_its_age(store) -> None:
    intentions, _engine = store
    await intentions.remember(
        cue="周末",
        action="周末陪你看那部片子",
        now=(NOW - timedelta(days=3)).isoformat(),
    )
    line = await open_loops(intentions, FakeClock(NOW), "在吗")
    assert line is not None
    assert "周末陪你看那部片子" in line
    assert "3 天前说的" in line
    assert "别追着问" in line


@pytest.mark.asyncio
async def test_a_followed_up_commitment_is_not_offered_again(store) -> None:
    intentions, _engine = store
    row = await intentions.remember(
        cue="周末", action="周末陪你看那部片子", now=NOW.isoformat()
    )
    await intentions.mark_followed_up(str(row["intention_id"]))
    assert await open_loops(intentions, FakeClock(NOW), "在吗") is None


@pytest.mark.asyncio
async def test_a_finished_commitment_is_not_offered(store) -> None:
    intentions, _engine = store
    row = await intentions.remember(
        cue="周末", action="周末陪你看那部片子", now=NOW.isoformat()
    )
    await intentions.complete(str(row["intention_id"]))
    assert await open_loops(intentions, FakeClock(NOW), "在吗") is None


@pytest.mark.asyncio
async def test_at_most_three_are_offered(store) -> None:
    intentions, _engine = store
    for index in range(6):
        await intentions.remember(
            cue=f"话题{index}", action=f"第 {index} 件事", now=NOW.isoformat()
        )
    line = await open_loops(intentions, FakeClock(NOW), "在吗")
    assert line is not None
    assert line.count("- ") == 3


@pytest.mark.asyncio
async def test_without_a_store_nothing_is_contributed() -> None:
    assert await open_loops(None, FakeClock(NOW), "在吗") is None
