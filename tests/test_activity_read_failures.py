"""两处「坏监听不拖垮步骤」的捕获要留痕迹：广播丢了与本来没有终态是两件事。"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest_asyncio

from sora.application.activity import ActivityStore
from sora.application.activity_autonomy import work_is_pending
from sora.application.activity_execution import ActivityStepService
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine


class _BrokenInitiatives:
    async def list_proposed(self, limit: int = 1):
        raise RuntimeError("initiative store offline")


class _TerminalSnapshot:
    phase = "succeeded"
    step_id = "step-1"

    def to_dict(self) -> dict:
        return {"step_id": self.step_id, "phase": self.phase}


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "activity-reading.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_a_broken_offer_probe_is_logged(caplog) -> None:
    """探测失败仍然回答「不知道」，但日志里要看得出是探测坏了。"""

    with caplog.at_level(logging.WARNING):
        pending = await work_is_pending(_BrokenInitiatives())

    assert pending is None
    assert "proposed-offer probe failed" in caplog.text


async def test_a_failed_step_broadcast_is_logged(engine, caplog) -> None:
    """广播失败仍然不失败步骤，但日志里要看得出这条终态没送出去。"""

    service = ActivityStepService(
        engine,
        activity=ActivityStore(engine),
        clock=FakeClock(datetime(2026, 10, 4, 6, 0, tzinfo=UTC)),
        runtime_instance_id="reading-test",
    )

    async def boom(_type: str, _payload: dict) -> None:
        raise RuntimeError("window listener offline")

    service.set_emitter(boom)
    with caplog.at_level(logging.WARNING):
        await service.publish(_TerminalSnapshot())

    assert "step state broadcast failed" in caplog.text
