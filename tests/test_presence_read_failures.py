"""好奇心与负荷的读失败要留警告：没有问题要问与读不到，是两件事。"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest_asyncio

from sora.presence.curiosity_producer import CuriosityProducer
from sora.presence.energy import EnergyStore
from sora.store import apply_migrations, create_engine, dispose_engine


class _BrokenGoals:
    async def list_goals(self, status: str):
        raise RuntimeError("goal store offline")


class _BrokenLedger:
    async def snapshot(self, scope: str):
        raise RuntimeError("budget ledger offline")


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "presence-reading.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_a_broken_goal_read_is_logged(caplog) -> None:
    """目标读坏仍然不问，但日志里要看得出是读坏了。"""

    producer = CuriosityProducer(object(), goals=_BrokenGoals())
    with caplog.at_level(logging.WARNING):
        questions = await producer._from_paused_goals()

    assert questions == []
    assert "curiosity: paused goal read failed" in caplog.text


async def test_a_broken_budget_ledger_read_is_logged(engine, caplog) -> None:
    """负荷读数失败仍然答「不知道」，但日志里要看得出是账本读坏了。"""

    store = EnergyStore(engine)
    with caplog.at_level(logging.WARNING):
        view = await store.background_budget_view(
            _BrokenLedger(), object(), ("request_count",)
        )

    assert view is None
    assert "energy: budget ledger read failed" in caplog.text
