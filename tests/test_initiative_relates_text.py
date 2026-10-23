"""「相关事件」读得懂：id 换成一句话（P-127）。

P-125 把候选的四要素放进了消息行 ✓，P-126 把它们放进了 tooltip ✓——但"相关事件"
那一行印的是**原始 id** ✗（`相关事件：4f3a…`）。id 是行键，不是人能读的话 ✗；
而壳没有库，自己翻不了 ✗。

这一片：**在她说话的那一刻**（源行还在手上）把 id 解析成文字 ✓，**存在消息行上** ✓
（源行后来被拿走，记录仍然说得清她当时指的是什么 ✓），随广播 / 历史 / snapshot 一起走 ✓。

本文件钉住四条：

- 纪念日 → 那天她记下的**原话**（landmark label）✓；
- 约定 → 人自己写下的**承诺原文**（cue）✓；
- 念头 → **通用短语**，且**绝不包含念头的私密正文** ✓（隐私负对照）；
- 钟点句 → 没有相关事件，也没有文字 ✓。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore, MessageStatus
from sora.application.initiative_speaker import REFLECTION_RELATES_TEXT, InitiativeSpeaker
from sora.cognition.reflection import ReflectionStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.ports.clock import FakeClock
from sora.presence.agenda import AgendaStore
from sora.presence.temporal import TemporalRitualStore
from sora.store import apply_migrations, create_engine, dispose_engine


def local_at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, day, hour, minute).astimezone(UTC)


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "relates-text.db")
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


async def _landmark(rig, label: str) -> str:
    landmark = await rig["temporal"].record_landmark(label=label)
    async with rig["engine"].begin() as conn:
        await conn.execute(
            text("UPDATE temporal_landmarks SET occurred_at = :ts WHERE landmark_id = :id"),
            {
                "ts": local_at(23, 14, 0).replace(year=2025).isoformat(),
                "id": landmark["landmark_id"],
            },
        )
    return str(landmark["landmark_id"])


async def test_an_anniversary_carries_the_words_the_person_used(rig) -> None:
    landmark_id = await _landmark(rig, "第一次一起看展")
    spoken, events = await _speak(rig)
    assert spoken is not None
    assert spoken["initiative_relates_to"] == landmark_id
    assert spoken["initiative_relates_to_text"] == "第一次一起看展"

    broadcast = [p for kind, p in events if kind == "conversation.message"][-1]
    assert broadcast["initiative_relates_to_text"] == "第一次一起看展"

    rows = await rig["conversations"].history(spoken["conversation_id"], limit=5)
    assistant = [row for row in rows if row.role == "assistant"]
    assert assistant[0].initiative_relates_to_text == "第一次一起看展"

    snapshot = await rig["conversations"].snapshot(spoken["conversation_id"])
    entry = [m for m in snapshot["messages"] if m["role"] == "assistant"][-1]
    assert entry["initiative_relates_to_text"] == "第一次一起看展"


async def test_a_commitment_carries_the_promise_in_the_persons_own_words(rig) -> None:
    due = rig["clock"].now() - timedelta(days=1)
    async with rig["engine"].begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO prospective_intentions (intention_id, cue, action, due_at, "
                "status, source_evidence_id, created_at, updated_at) VALUES "
                "(:iid, '给她挑生日礼物', '挑礼物', :due, 'open', 'ev1', :ts, :ts)"
            ),
            {"iid": "i1", "due": due.isoformat(), "ts": rig["clock"].now().isoformat()},
        )
    spoken, _events = await _speak(rig)
    assert spoken is not None
    assert spoken["initiative_relates_to"] == "i1"
    assert spoken["initiative_relates_to_text"] == "给她挑生日礼物"


async def test_a_reflection_never_copies_its_private_text(rig) -> None:
    """The negative control this slice exists for.

    A reflection is her private inner life. The candidate deliberately does not
    read it back (see `_reflection_candidate`); resolving the id to its text
    here would have leaked the note into a chat tooltip one row at a time.
    """

    secret = "我其实有点怕被丢下"
    now = rig["clock"].now()
    async with rig["engine"].begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO reflections (reflection_id, kind, text, evidence_json, "
                "confidence, status, created_at) VALUES "
                "('r1', 'observation', :secret, '[]', 0.6, 'active', :ts)"
            ),
            {"secret": secret, "ts": (now - timedelta(hours=1)).isoformat()},
        )
    spoken, events = await _speak(rig)
    assert spoken is not None
    assert spoken["initiative_relates_to"] == "r1"
    assert spoken["initiative_relates_to_text"] == REFLECTION_RELATES_TEXT
    assert secret not in (spoken["initiative_relates_to_text"] or "")
    broadcast = [p for kind, p in events if kind == "conversation.message"][-1]
    assert secret not in str(broadcast), "the private note reached the broadcast"
    rows = await rig["conversations"].history(spoken["conversation_id"], limit=5)
    assert secret not in str([row.initiative_relates_to_text for row in rows])


async def test_a_clock_line_has_no_related_event_and_no_text(rig) -> None:
    spoken, _events = await _speak(rig)
    assert spoken is not None
    assert spoken["initiative_id"] == "idle.poke"
    assert spoken["initiative_relates_to"] is None
    assert spoken["initiative_relates_to_text"] is None