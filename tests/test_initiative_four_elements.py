"""主动候选的四要素（product spec :128 / 审计 G-11）。

标尺原文：候选必须带 **原因、相关事件、有效期与希望发生的结果** ✓。
P-114 落了原因 ✓；这一片落另外三个 ✓——**相关事件**（landmark / 约定 / 念头 id ✓）、
**有效期**（纪念日到当天结束 ✓、约定到宽限期结束 ✓、念头到 3 天后 ✓、
钟点句到当天结束 ✓）、**希望发生的结果**（每个 trigger 一条声明的愿望 ✓）。

本文件钉住：

- **愿望表双向**：每个语料 trigger 都有愿望，且没有孤儿；
- **真说一句时四要素都在**：返回值、广播、历史行三处一致 ✓；
- **不同来源的有效期不同** ✓；**钟点句不挂相关事件** ✓。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore, MessageStatus
from sora.application.initiative_speaker import InitiativeSpeaker
from sora.cognition.reflection import ReflectionStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.cognition.store import CognitionStore
from sora.persona.initiatives import (
    INITIATIVES,
    WANTED_OUTCOMES,
    wanted_outcome_for,
)
from sora.ports.clock import FakeClock
from sora.presence.agenda import AgendaStore
from sora.presence.temporal import TemporalRitualStore
from sora.store import apply_migrations, create_engine, dispose_engine


def local_at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, day, hour, minute).astimezone(UTC)


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "four-elements.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE relationship_state SET trust = 0.7, familiarity = 0.4 WHERE id = 1")
        )
    clock = FakeClock(local_at(23, 14, 0))
    speaker = InitiativeSpeaker(
        conversations,
        relationship,
        engine,
        clock=clock,
        agenda=AgendaStore(engine, clock=clock),
        temporal=TemporalRitualStore(engine, clock=clock),
        reflection=ReflectionStore(engine),
    )
    conversation_id = await conversations.create_conversation(title="对话")
    yield {
        "engine": engine,
        "conversations": conversations,
        "speaker": speaker,
        "clock": clock,
        "temporal": speaker._temporal,
        "reflection": speaker._reflection,
        "cognition": CognitionStore(engine),
        "conversation_id": conversation_id,
    }
    await dispose_engine(engine)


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
    events: list[tuple[str, dict]] = []

    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    spoken = await rig["speaker"].maybe_speak_on_tick(
        last_user_message_at=at.isoformat(), emit=emit
    )
    return spoken, events


def _local_day_end() -> str:
    """23:59:59 of the fake clock's LOCAL day, in the machine's local zone."""

    return local_at(23, 14, 0).astimezone().replace(
        hour=23, minute=59, second=59, microsecond=0
    ).isoformat()


def test_every_trigger_has_one_wanted_outcome() -> None:
    triggers = {item.trigger for item in INITIATIVES}
    assert triggers == set(WANTED_OUTCOMES)
    for trigger, outcome in WANTED_OUTCOMES.items():
        assert outcome.strip(), trigger
        assert "。" in outcome, outcome
    for item in INITIATIVES:
        assert wanted_outcome_for(item) == WANTED_OUTCOMES[item.trigger]


async def _landmark(rig) -> str:
    landmark = await rig["temporal"].record_landmark(label="一个日子")
    async with rig["engine"].begin() as conn:
        await conn.execute(
            text("UPDATE temporal_landmarks SET occurred_at = :ts WHERE landmark_id = :id"),
            {
                "ts": local_at(23, 14, 0).replace(year=2025).isoformat(),
                "id": landmark["landmark_id"],
            },
        )
    return str(landmark["landmark_id"])


async def test_a_candidate_carries_all_four_elements(rig) -> None:
    landmark_id = await _landmark(rig)
    spoken, events = await _speak(rig)
    assert spoken is not None
    assert spoken["initiative_id"] == "anniversary.shared"
    assert spoken["initiative_relates_to"] == landmark_id
    assert spoken["initiative_expires_at"] == _local_day_end()
    assert spoken["initiative_wanted_outcome"] == WANTED_OUTCOMES["agenda.anniversary"]

    broadcast = [p for kind, p in events if kind == "conversation.message"][-1]
    assert broadcast["initiative_relates_to"] == landmark_id
    assert broadcast["initiative_wanted_outcome"] == WANTED_OUTCOMES["agenda.anniversary"]

    rows = await rig["conversations"].history(spoken["conversation_id"], limit=5)
    assistant = [row for row in rows if row.role == "assistant"]
    assert assistant[0].initiative_relates_to == landmark_id
    assert assistant[0].initiative_wanted_outcome == WANTED_OUTCOMES["agenda.anniversary"]


async def test_a_commitment_candidate_expires_with_its_grace_window(rig) -> None:
    due = rig["clock"].now() - timedelta(days=1)
    async with rig["engine"].begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO prospective_intentions (intention_id, cue, action, due_at, "
                "status, source_evidence_id, created_at, updated_at) VALUES "
                "(:iid, '整理那个东西', '整理', :due, 'open', 'ev1', :ts, :ts)"
            ),
            {"iid": "i1", "due": due.isoformat(), "ts": rig["clock"].now().isoformat()},
        )
    spoken, _events = await _speak(rig)
    assert spoken is not None
    assert spoken["initiative_id"] == "memory.nudge"
    assert spoken["initiative_relates_to"] == "i1"
    assert spoken["initiative_expires_at"] == (due + timedelta(days=3)).isoformat()


async def test_a_clock_line_has_an_outcome_but_no_related_event(rig) -> None:
    spoken, _events = await _speak(rig)
    assert spoken is not None
    assert spoken["initiative_id"] == "idle.poke"
    assert spoken["initiative_relates_to"] is None
    assert spoken["initiative_wanted_outcome"] == WANTED_OUTCOMES["idle.long"]
    assert spoken["initiative_expires_at"] == _local_day_end()
