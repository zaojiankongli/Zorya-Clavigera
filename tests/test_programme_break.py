# R7b 的门禁：节目单的休息段里她不开口。
#
# 规则在节目单里声明（max_sentences = 0），speaker 只照做并记下原因；
# 同一次调用在非休息段仍然会走完整的候选判定。

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.application.initiative_speaker import InitiativeSpeaker
from sora.application.programme import Programme, ProgrammeRunner, Segment
from sora.cognition.relationship import SelfRelationshipStore
from sora.store import apply_migrations, create_engine, dispose_engine


class _Clock:
    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now

    def advance(self, **delta: int) -> None:
        self._now = self._now + timedelta(**delta)


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "programme-break.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    clock = _Clock(datetime(2026, 11, 12, 20, 0, tzinfo=UTC))
    yield conversations, relationship, engine, clock
    await dispose_engine(engine)


def _programme(kind: str) -> Programme:
    return Programme(
        segments=(
            Segment(
                segment_id="seg",
                title="这一段",
                goal="测试用",
                minutes=10,
                kind=kind,
            ),
        )
    )


async def _silence_last(speaker: InitiativeSpeaker) -> dict:
    state = await speaker._state()
    return dict(state.get("silence_last") or {})


@pytest_asyncio.fixture
async def rig_with_break(tmp_path: Path):
    engine = await create_engine(tmp_path / "programme-break-2.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    clock = _Clock(datetime(2026, 11, 12, 20, 0, tzinfo=UTC))
    yield conversations, relationship, engine, clock
    await dispose_engine(engine)


async def test_a_break_segment_records_the_programme_reason(rig_with_break) -> None:
    conversations, relationship, engine, clock = rig_with_break
    programme = ProgrammeRunner(_programme("break"), clock=clock)
    speaker = InitiativeSpeaker(
        conversations, relationship, engine, clock=clock, programme=programme
    )
    spoken = await speaker.maybe_speak_on_tick(
        last_user_message_at=(clock.now() - timedelta(hours=3)).isoformat()
    )
    assert spoken is None
    last = await _silence_last(speaker)
    assert last.get("reason") == "programme_break"


async def test_a_talk_segment_does_not_use_the_programme_reason(rig) -> None:
    conversations, relationship, engine, clock = rig
    programme = ProgrammeRunner(_programme("talk"), clock=clock)
    speaker = InitiativeSpeaker(
        conversations, relationship, engine, clock=clock, programme=programme
    )
    await speaker.maybe_speak_on_tick(
        last_user_message_at=(clock.now() - timedelta(hours=3)).isoformat()
    )
    last = await _silence_last(speaker)
    assert last.get("reason") != "programme_break"
