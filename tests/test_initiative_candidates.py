"""她先开口时，理由可以是一件真事（P-116 / 审计 G-11 的候选来源）。

Before this slice the presence pump could only fire THREE triggers: clock.late /
idle.long / relationship.neglect. The corpus has FIFTEEN. Ten triggers -- the
ones the person would find most human (a due commitment, a shared anniversary,
her own work, a low mood) had **no candidate source at all**, so the words
existed and could never be said.

This slice wires the first two real sources:

- **agenda.anniversary** -- a landmark the person recorded, whose month/day is
  today, from an earlier year; the episode carries the year (once a year);
- **memory.pending_commitment** -- an open intention whose date arrived, within
  a 3-day grace window (older belongs to the agenda sweep, not to nagging).

Both reuse the SAME stage gate, daily cap and cooldown as the clock lines. A
candidate is only considered after 30 minutes of silence: raising a promise one
second after answering you is a switch, not a person.

Nothing here runs a Provider.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore, MessageStatus
from sora.application.initiative_speaker import (
    CANDIDATE_MIN_SILENCE_MIN,
    InitiativeSpeaker,
)
from sora.cognition.relationship import SelfRelationshipStore
from sora.persona.initiatives import TRIGGER_REASONS
from sora.ports.clock import FakeClock
from sora.presence.agenda import AgendaStore
from sora.presence.temporal import TemporalRitualStore
from sora.store import apply_migrations, create_engine, dispose_engine


def local_at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, day, hour, minute).astimezone(UTC)


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "candidates.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE relationship_state SET trust = 0.7, familiarity = 0.4 WHERE id = 1")
        )
    agenda = AgendaStore(engine, clock=FakeClock(local_at(23, 14, 0)))
    temporal = TemporalRitualStore(engine, clock=FakeClock(local_at(23, 14, 0)))
    clock = FakeClock(local_at(23, 14, 0))
    speaker = InitiativeSpeaker(
        conversations, relationship, engine, clock=clock, agenda=agenda, temporal=temporal
    )
    conversation_id = await conversations.create_conversation(title="对话")
    yield engine, conversations, speaker, temporal, conversation_id
    await dispose_engine(engine)


async def _last_user(engine: ConversationStore, conversation_id: str, at: datetime) -> str:
    await engine.insert_message(
        conversation_id=conversation_id,
        role="user",
        content="嗯。",
        status=MessageStatus.COMPLETE.value,
    )
    async with engine._engine.begin() as conn:  # type: ignore[attr-defined]
        await conn.execute(
            text("UPDATE messages SET created_at = :ts WHERE role = 'user'"),
            {"ts": at.isoformat()},
        )
    return at.isoformat()


async def _say(rig, *, silence_minutes: int):
    engine, conversations, speaker, temporal, conversation_id = rig
    now = speaker._clock.now()  # type: ignore[attr-defined]
    at = now - timedelta(minutes=silence_minutes)
    # Seed the last user message with an explicit timestamp.
    await conversations.insert_message(
        conversation_id=conversation_id,
        role="user",
        content="嗯。",
        status=MessageStatus.COMPLETE.value,
    )
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE messages SET created_at = :ts WHERE role = 'user'"),
            {"ts": at.isoformat()},
        )
    return await speaker.maybe_speak_on_tick(last_user_message_at=at.isoformat())


async def test_a_shared_date_makes_her_speak_first(rig) -> None:
    """**纪念日**：她记着的那个日子又到了——她先开口。"""

    engine, conversations, speaker, temporal, conversation_id = rig
    landmark = await temporal.record_landmark(label="一起把那个 bug 改到凌晨三点")
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE temporal_landmarks SET occurred_at = :ts WHERE landmark_id = :id"),
            {
                "ts": local_at(23, 14, 0).replace(year=2025).isoformat(),
                "id": landmark["landmark_id"],
            },
        )
    spoken = await _say(rig, silence_minutes=60)
    assert spoken is not None
    assert spoken["initiative_id"] == "anniversary.shared"
    assert spoken["initiative_reason"] == TRIGGER_REASONS["agenda.anniversary"]
    rows = await conversations.history(spoken["conversation_id"], limit=5)
    assistant = [row for row in rows if row.role == "assistant"]
    assert assistant, [(row.role, row.created_at) for row in rows]
    assert assistant[0].initiative_reason == TRIGGER_REASONS["agenda.anniversary"]


async def test_a_due_commitment_makes_her_ask(rig) -> None:
    """**到期的约定**：她来问一句（来源是真实行，不是编的）。"""

    engine, conversations, speaker, temporal, conversation_id = rig
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO prospective_intentions (intention_id, cue, action, due_at, "
                "status, source_evidence_id, created_at, updated_at) VALUES "
                "(:iid, '整理那个东西', '整理', :due, 'open', 'ev1', :ts, :ts)"
            ),
            {
                "iid": "i1",
                "due": (speaker._clock.now() - timedelta(days=1)).isoformat(),  # type: ignore[attr-defined]
                "ts": speaker._clock.now().isoformat(),  # type: ignore[attr-defined]
            },
        )
    spoken = await _say(rig, silence_minutes=60)
    assert spoken is not None
    assert spoken["initiative_id"] == "memory.nudge"
    assert spoken["initiative_reason"] == TRIGGER_REASONS["memory.pending_commitment"]


async def test_an_old_commitment_is_not_nagged(rig) -> None:
    """**过期很久的约定不催**：那是 agenda sweep 的事，不是唠叨。"""

    engine, conversations, speaker, temporal, conversation_id = rig
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO prospective_intentions (intention_id, cue, action, due_at, "
                "status, source_evidence_id, created_at, updated_at) VALUES "
                "(:iid, '很久以前的事', '做', :due, 'open', 'ev1', :ts, :ts)"
            ),
            {
                "iid": "old",
                "due": (speaker._clock.now() - timedelta(days=10)).isoformat(),  # type: ignore[attr-defined]
                "ts": speaker._clock.now().isoformat(),  # type: ignore[attr-defined]
            },
        )
    assert await speaker._commitment_candidate(speaker._clock.now()) is None  # type: ignore[attr-defined]


async def test_a_candidate_waits_for_some_silence(rig) -> None:
    """**沉默不够就别说**：刚答完你一句，马上抛出一个纪念日像开关。"""

    engine, conversations, speaker, temporal, conversation_id = rig
    landmark = await temporal.record_landmark(label="一个日子")
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE temporal_landmarks SET occurred_at = :ts WHERE landmark_id = :id"),
            {
                "ts": local_at(23, 14, 0).replace(year=2025).isoformat(),
                "id": landmark["landmark_id"],
            },
        )
    spoken = await _say(rig, silence_minutes=CANDIDATE_MIN_SILENCE_MIN - 20)
    assert spoken is None
