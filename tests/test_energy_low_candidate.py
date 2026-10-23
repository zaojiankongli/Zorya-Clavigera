"""她累了一天，会说一句（P-129 / life.energy_low）。

标尺里 `self.sleepy` 挂在 `life.energy_low` 上，只在 night/late 两个时段 ✓——但
「我有点困了」是一个**关于她自己的状态**的断言 ✗，时钟一个人证不明它 ✗。

这一片让**她自己的负荷读数**来作证：`EnergyStore.load_view()` 里两件事任一为 `low`
才说 ✓——

- `social_energy` 是「今天聊掉的」的倒数 ✓：一天说太多，就是没有余力了 ✓；
- `cognitive_load` 是 `rest` 这条需要的同一个 band ✓：忙了一天，从另一边说同一件事 ✓。

**安静的一天不是「用完了」，是安静** ✓：那种日子她不说困 ✓（负对照）。

本文件钉住：

- 夜里 + 一个说了很多话的白天 → 说 `self.sleepy` ✓；
- 夜里 + 安静的一天 → **不说** ✓（`idle.poke`，不是困）；
- 说着很多话的白天 + 下午 → **不说** ✓（时段窗在语料里，不在这个候选里）；
- 同一天只说一次 ✓（episode 去重 ✓）。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore, MessageStatus
from sora.application.initiative_speaker import InitiativeSpeaker
from sora.cognition.relationship import SelfRelationshipStore
from sora.ports.clock import FakeClock
from sora.presence.agenda import AgendaStore
from sora.presence.energy import EnergyStore
from sora.presence.temporal import TemporalRitualStore
from sora.store import apply_migrations, create_engine, dispose_engine


def local_at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, 23, hour, minute).astimezone(UTC)


async def _rig(tmp_path: Path, *, hour: int):
    engine = await create_engine(tmp_path / f"energy-low-{hour}.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE relationship_state SET trust = 0.7, familiarity = 0.4 WHERE id = 1")
        )
    clock = FakeClock(local_at(hour, 14))
    energy = EnergyStore(engine, clock=clock)
    speaker = InitiativeSpeaker(
        conversations,
        relationship,
        engine,
        clock=clock,
        agenda=AgendaStore(engine, clock=clock),
        temporal=TemporalRitualStore(engine, clock=clock),
        energy=energy,
    )
    conversation_id = await conversations.create_conversation(title="对话")
    yield {
        "engine": engine,
        "conversations": conversations,
        "speaker": speaker,
        "clock": clock,
        "energy": energy,
        "conversation_id": conversation_id,
    }
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    async for value in _rig(tmp_path, hour=23):
        yield value


@pytest_asyncio.fixture
async def afternoon_rig(tmp_path: Path):
    async for value in _rig(tmp_path, hour=14):
        yield value


async def _fill_today(rig, *, messages: int) -> None:
    """Put `messages` rows on today's local date (they are what the load counts)."""

    now = rig["clock"].now()
    async with rig["engine"].begin() as conn:
        for index in range(messages):
            await conn.execute(
                text(
                    "INSERT INTO messages (id, conversation_id, role, content, "
                    "created_at, status) VALUES (:id, :cid, 'assistant', '嗯。', :ts, 'complete')"
                ),
                {
                    "id": f"m{index}",
                    "cid": rig["conversation_id"],
                    "ts": (now - timedelta(minutes=index)).isoformat(),
                },
            )


async def _speak(rig, *, silence_minutes: int = 60):
    now = rig["clock"].now()
    at = now - timedelta(minutes=silence_minutes)
    await rig["conversations"].insert_message(
        conversation_id=rig["conversation_id"],
        role="user",
        content="嗯。",
        status=MessageStatus.COMPLETE.value,
    )
    async with rig["engine"].begin() as conn:
        await conn.execute(
            text("UPDATE messages SET created_at = :ts WHERE role = 'user'"),
            {"ts": at.isoformat()},
        )
    spoken = await rig["speaker"].maybe_speak_on_tick(
        last_user_message_at=at.isoformat(),
    )
    return spoken


async def test_a_day_that_used_her_up_says_she_is_sleepy(rig) -> None:
    await _fill_today(rig, messages=40)  # well past the 20-message high band
    spoken = await _speak(rig)
    assert spoken is not None
    assert spoken["initiative_id"] == "self.sleepy"
    assert spoken["initiative_relates_to"] is None
    assert spoken["initiative_expires_at"]


async def test_a_quiet_day_is_quiet_not_sleepy(rig) -> None:
    """Negative control: nothing was spent, so there is nothing to be tired about."""

    spoken = await _speak(rig)
    assert spoken is not None
    assert spoken["initiative_id"] != "self.sleepy", (
        "a quiet day was reported as a spent one; the load read must gate the line"
    )


async def test_the_sleepy_line_waits_for_its_hour(afternoon_rig) -> None:
    """The hour lives in the corpus window, not in the candidate."""

    rig = afternoon_rig
    await _fill_today(rig, messages=40)
    spoken = await _speak(rig)
    assert spoken is not None
    assert spoken["initiative_id"] != "self.sleepy", (
        "the sleepy line fired in the afternoon; the corpus window was bypassed"
    )


async def test_she_says_it_once_a_day(rig) -> None:
    await _fill_today(rig, messages=40)
    first = await _speak(rig)
    assert first is not None and first["initiative_id"] == "self.sleepy"
    rig["clock"].advance(minutes=60)
    second = await _speak(rig)
    assert second is not None
    assert second["initiative_id"] != "self.sleepy", (
        "the same day was declared spent twice; episode dedupe did not hold"
    )