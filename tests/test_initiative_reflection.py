"""她自己的念头也能让她先开口（P-118 / 审计 G-11 的候选来源）。

P-116 接上了纪念日与到期约定。语料里还有一条：**life.reflection**（`self.opinion`：
「我想说个事，你别嫌我烦。」/「我今天想了很久一件事，想跟你说说。」/「有句话我憋了一天了。」）
——它此前**没有任何来源** ✗。这一片把它接到**她已经记下的 reflection 行**上：
有证据、已生效（非 provisional）、**最近 3 天内**记的 → 她可以先开口。

两条诚实边界：

- **行本身不会被念出来** ✓：语料只说"我最近在想一件事"，**不会把私下的 reflection
  原文倒进聊天** ✓；你要是问"什么事"，下一轮提示词里本来就有 `reflection.list_active` ✓。
- **一条只提一次** ✓（episode = reflection id）+ **同一天额度** ✓（走同一套 `_pick`）。

Nothing here runs a Provider.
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
from sora.persona.initiatives import TRIGGER_REASONS
from sora.ports.clock import FakeClock
from sora.presence.agenda import AgendaStore
from sora.presence.temporal import TemporalRitualStore
from sora.store import apply_migrations, create_engine, dispose_engine


def local_at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, day, hour, minute).astimezone(UTC)


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "reflection-source.db")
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
    reflection = ReflectionStore(engine)
    cognition = CognitionStore(engine)
    conversation_id = await conversations.create_conversation(title="对话")
    speaker = InitiativeSpeaker(
        conversations,
        relationship,
        engine,
        clock=clock,
        agenda=AgendaStore(engine, clock=clock),
        temporal=TemporalRitualStore(engine, clock=clock),
        reflection=reflection,
    )
    yield {
        "engine": engine,
        "conversations": conversations,
        "reflection": reflection,
        "cognition": cognition,
        "speaker": speaker,
        "clock": clock,
        "conversation_id": conversation_id,
    }
    await dispose_engine(engine)


async def _record(
    rig,
    *,
    text_content: str = "我好像总是先想最坏的结果。",
    provisional: bool = False,
) -> dict:
    evidence = await rig["cognition"].append_evidence(
        content="用户说先想想最坏的情况", source="p118-test"
    )
    return await rig["reflection"].add_reflection(
        kind="observation",
        text_content=text_content,
        evidence=[f"evidence:{evidence}"],
        confidence=0.6,
        provisional=provisional,
    )


async def _speak(rig, *, silence_minutes: int = 60):
    engine = rig["engine"]
    now = rig["clock"].now()
    at = now - timedelta(minutes=silence_minutes)
    await rig["conversations"].insert_message(
        conversation_id=rig["conversation_id"],
        role="user",
        content="嗯。",
        status=MessageStatus.COMPLETE.value,
    )
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE messages SET created_at = :ts WHERE role = 'user'"),
            {"ts": at.isoformat()},
        )
    return await rig["speaker"].maybe_speak_on_tick(last_user_message_at=at.isoformat())


async def test_a_recent_reflection_makes_her_speak_first(rig) -> None:
    """**最近记下的念头** → 她先开口，消息行带理由。"""

    await _record(rig)
    spoken = await _speak(rig)
    assert spoken is not None
    assert spoken["initiative_id"] == "self.opinion"
    assert spoken["initiative_reason"] == TRIGGER_REASONS["life.reflection"]
    rows = await rig["conversations"].history(spoken["conversation_id"], limit=5)
    assistant = [row for row in rows if row.role == "assistant"]
    assert assistant and assistant[0].initiative_reason == TRIGGER_REASONS["life.reflection"]


async def test_an_old_reflection_is_not_raised(rig) -> None:
    """**很久以前记的念头不再提**：只在最近 3 天内。"""

    await _record(rig)
    async with rig["engine"].begin() as conn:
        await conn.execute(
            text("UPDATE reflections SET created_at = :ts"),
            {"ts": (rig["clock"].now() - timedelta(days=10)).isoformat()},
        )
    assert await rig["speaker"]._reflection_candidate(rig["clock"].now()) is None


async def test_a_provisional_reflection_is_not_a_source(rig) -> None:
    """**还没生效的候选不算**：prompt 也是只读 active 的。"""

    await _record(rig, provisional=True)
    assert await rig["speaker"]._reflection_candidate(rig["clock"].now()) is None


async def test_the_same_reflection_is_raised_once(rig) -> None:
    """**一条只提一次**：第二次 tick 不再拿同一个念头当理由。"""

    await _record(rig)
    first = await _speak(rig)
    assert first is not None and first["initiative_id"] == "self.opinion"
    second = await _speak(rig, silence_minutes=90)
    assert second is None or second["initiative_id"] != "self.opinion"
