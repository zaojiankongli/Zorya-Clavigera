"""规格 §5：她可以安静陪着；「在跑但从没开口」与「根本没在跑」必须是两件事。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest_asyncio
from starlette.testclient import TestClient

from sora.application.activity import ActivityStore
from sora.application.activity_autonomy import AutonomyPolicy
from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import ActivityStepService
from sora.application.cadence import COMPANION
from sora.application.pulse import PresencePulse
from sora.ipc import CoreContext, create_ipc_app
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

BASE = datetime(2026, 11, 15, 6, 0, tzinfo=UTC)
TOKEN = "quiet-token"


class _Clock:
    def now(self):
        return BASE


class _Runs:
    def has_active_run(self) -> bool:
        return False


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "quiet-companion.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


def _ctx(engine, pulse) -> CoreContext:
    service = ActivityStepService(
        engine,
        activity=ActivityStore(engine),
        clock=FakeClock(BASE),
        runtime_instance_id="quiet-runtime",
        budget=ActivityBudgetStore(engine, clock=FakeClock(BASE)),
        budget_limits=BudgetLimits(request_count=10, input_tokens=1000, output_tokens=1000),
    )
    ctx = CoreContext(
        token=TOKEN,
        data_dir=str(Path(engine.url.database or ".")),
        health_fn=lambda: None,
        steps=service,
        autonomy_policy=AutonomyPolicy(enabled=True),
        autonomy_budget=BudgetLimits(request_count=10, input_tokens=1000, output_tokens=1000),
    )
    ctx.presence_pulse = pulse
    return ctx


def _status(engine, pulse) -> dict:
    from uuid import uuid4

    client = TestClient(create_ipc_app(_ctx(engine, pulse)))
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "v": 1,
                "id": str(uuid4()),
                "revision": 0,
                "type": "auth",
                "payload": {"token": TOKEN},
            }
        )
        assert ws.receive_json()["type"] == "hello.ack"
        ws.send_json(
            {
                "v": 1,
                "id": str(uuid4()),
                "revision": 0,
                "type": "autonomy.status",
                "payload": {},
            }
        )
        reply = ws.receive_json()
    assert reply["type"] == "autonomy.state", reply
    return reply["payload"]


async def test_a_quiet_pulse_counts_its_ticks_and_never_fires() -> None:
    """安静陪着：心跳照常走，fired 一直是 0。"""

    async def never_ready():
        return None

    pulse = PresencePulse(
        policy=COMPANION,
        runs=_Runs(),
        on_ready=never_ready,
        clock=_Clock(),
    )
    for _ in range(3):
        await pulse.tick_once()

    assert pulse.state.ticks == 3
    assert pulse.state.fired == 0


def test_the_status_reports_the_quiet_pulse_separately_from_no_pulse(engine) -> None:
    """读数分开两件事：没有这一项（None）与「在跑但没开口」（计数为零）。"""

    async def never_ready():
        return None

    pulse = PresencePulse(
        policy=COMPANION,
        runs=_Runs(),
        on_ready=never_ready,
        clock=_Clock(),
    )
    quiet = _status(engine, pulse)
    silent = _status(engine, None)

    assert quiet["pulse"] is not None
    assert quiet["pulse"]["policy"] == COMPANION.name
    assert quiet["pulse"]["fired"] == 0
    assert silent["pulse"] is None
