"""仪式的时刻与修改（P-75）。

temporal-rituals §8：「仪式是双方认可、可重复的共同活动」，「**仪式必须可以跳过、暂停和修改**」。

跳过 ✓（P-72）、暂停 ✓（P-72）、**修改** ✗——这一片补上第三样 ✓。

这一片之前**两处**不成立 ✓：

- **改不了** ✓：一个写错的名字、或者一个定错了的周期，**没有路可以改** ✓；
- **时刻定不了** ✓：`create_ritual` 收得下 `first_at` ✓，但**没有人给它一个值** ✓——所以每个
  仪式都默认落在「从现在往后一整个周期」那个点上 ✓，而**没有说**那到底是哪一天 ✓。

这一片补上：

- **名字、周期、时刻都能改** ✓（一条 `temporal.ritual.update` ✓）；
- **移动的是还没到的那一次** ✓——已经过去的那几次**不改写** ✓（历史不是可以重写的 ✓）。
- **空名字被拒绝** ✓（没有名字的仪式不是仪式 ✓）。

本文件钉住：

- **名字能改** ✓、**周期能改** ✓、**时刻能挪** ✓；
- **挪的是还没到的那一次** ✓，**过去的不改** ✓；
- **空名字不写进去** ✓；**改一个不存在的不炸** ✓；
- 命令**在协议上、也有 handler** ✓。

Nothing here runs a Provider.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.ipc.server import CoreContext, handle_command
from sora.ports.clock import FakeClock
from sora.presence.temporal import TemporalRitualStore
from sora.protocol.messages import Envelope
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def temporal(tmp_path: Path):
    eng = await create_engine(tmp_path / "temporal-ritual-update.db")
    await apply_migrations(eng)
    clock = FakeClock(datetime(2026, 10, 21, 9, 0, tzinfo=UTC))
    yield TemporalRitualStore(eng, clock=clock)
    await dispose_engine(eng)


def _ctx(temporal: TemporalRitualStore, tmp_path: Path) -> CoreContext:
    async def health() -> bool:
        return True

    return CoreContext(
        token="t",
        data_dir=str(tmp_path),
        health_fn=health,
        temporal=temporal,
    )


async def test_the_name_can_be_changed(temporal: TemporalRitualStore) -> None:
    """A wrong name is not a life sentence."""
    ritual = await temporal.create_ritual(title="每���早安")
    updated = await temporal.update_ritual(ritual["ritual_id"], title="每天早上说早安")
    assert updated is not None
    assert updated["title"] == "每天早上说早安"
    overview = await temporal.ritual_overview()
    assert [item["title"] for item in overview] == ["每天早上说早安"]


async def test_the_cadence_can_be_changed(temporal: TemporalRitualStore) -> None:
    """Every day, or every week -- the person decides."""
    ritual = await temporal.create_ritual(title="复盘", schedule_hint="daily")
    updated = await temporal.update_ritual(ritual["ritual_id"], schedule_hint="weekly")
    assert updated is not None
    assert updated["schedule_hint"] == "weekly"


async def test_the_moment_can_be_moved(temporal: TemporalRitualStore) -> None:
    """The one still ahead of you moves; the ones already past do not."""
    ritual = await temporal.create_ritual(title="每天早安")
    done = await temporal.confirm_occurrence(ritual["occurrence_id"])
    assert done["state"] == "completed"
    overview = await temporal.ritual_overview()
    before = overview[0]["scheduled_for"]

    later = (temporal._clock.now() + timedelta(days=3, hours=7)).isoformat()
    updated = await temporal.update_ritual(ritual["ritual_id"], next_at=later)
    assert updated is not None
    overview = await temporal.ritual_overview()
    # The MOMENT moved to that instant. The stamp is written down in the
    # machine's own local zone now (P-86: the promise -- the wall clock hour
    # -- has to be readable out of the stamp), so the bytes differ from what
    # the caller passed while the instant does not.
    assert datetime.fromisoformat(overview[0]["scheduled_for"]) == datetime.fromisoformat(
        later
    ), "the open one moved"
    assert overview[0]["scheduled_for"] != before


async def test_the_past_is_not_rewritten(temporal: TemporalRitualStore) -> None:
    """What already happened is not something you can edit."""
    ritual = await temporal.create_ritual(title="每天早安")
    await temporal.confirm_occurrence(ritual["occurrence_id"])
    await temporal.update_ritual(
        ritual["ritual_id"], next_at=(temporal._clock.now() + timedelta(days=5)).isoformat()
    )
    async with temporal._engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT scheduled_for, state FROM ritual_occurrences "
                    "ORDER BY scheduled_for"
                )
            )
        ).all()
    completed = [row for row in rows if row[1] == "completed"]
    assert len(completed) == 1, "the completed one is still there"
    assert completed[0][0] < rows[-1][0], "the completed one kept its own moment"


async def test_a_ritual_without_a_name_is_refused(temporal: TemporalRitualStore) -> None:
    """A ritual with no name is not a ritual; refuse rather than write a blank one."""
    ritual = await temporal.create_ritual(title="每天早安")
    assert await temporal.update_ritual(ritual["ritual_id"], title="   ") is None
    overview = await temporal.ritual_overview()
    assert overview[0]["title"] == "每天早安", "the old name is still there"


async def test_updating_something_that_is_not_there(temporal: TemporalRitualStore) -> None:
    """No crash, no row."""
    assert await temporal.update_ritual("nope", title="x") is None


async def test_the_command_is_on_the_protocol_and_served(
    temporal: TemporalRitualStore, tmp_path: Path
) -> None:
    """The person changes it over the real command."""
    from sora.protocol.messages import CommandType

    assert CommandType.TEMPORAL_RITUAL_UPDATE.value == "temporal.ritual.update"
    ctx = _ctx(temporal, tmp_path)
    created = await handle_command(
        ctx, Envelope(type="temporal.ritual.create", payload={"title": "每天早安"})
    )
    ritual_id = created.payload["ritual"]["ritual_id"]
    reply = await handle_command(
        ctx,
        Envelope(
            type="temporal.ritual.update",
            payload={"ritual_id": ritual_id, "title": "每天早上说早安"},
        ),
    )
    assert reply.type == "temporal.state"
    assert reply.payload["ritual"]["title"] == "每天早上说早安"
    assert [item["title"] for item in reply.payload["rituals"]] == ["每天早上说早安"]


async def test_the_command_refuses_a_blank_name(
    temporal: TemporalRitualStore, tmp_path: Path
) -> None:
    """The command answers, it does not crash."""
    ctx = _ctx(temporal, tmp_path)
    created = await handle_command(
        ctx, Envelope(type="temporal.ritual.create", payload={"title": "每天早安"})
    )
    ritual_id = created.payload["ritual"]["ritual_id"]
    reply = await handle_command(
        ctx,
        Envelope(
            type="temporal.ritual.update",
            payload={"ritual_id": ritual_id, "title": "  "},
        ),
    )
    assert reply.type == "error"
    assert reply.payload["code"] == "invalid_request"
