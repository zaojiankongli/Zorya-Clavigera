# P0-1 主动回忆说出真实内容：改写材料带着用户真正提过的那件事，语料不再拿固定
# 轶事当真实台词；问出口的愿望留下跟进标记，让位给下一件。离线契约，零 Provider。
from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore, MessageStatus
from sora.application.initiative_speaker import InitiativeSpeaker
from sora.cognition.prospective import ProspectiveStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.persona.initiatives import INITIATIVES
from sora.ports.clock import FakeClock
from sora.ports.model import ModelChunk
from sora.presence.agenda import AgendaStore
from sora.presence.temporal import TemporalRitualStore
from sora.store import apply_migrations, create_engine, dispose_engine


def local_at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, day, hour, minute).astimezone(UTC)


class _FakeModel:
    def __init__(self, body: str = '改过的一句。') -> None:
        self.profile_id = 'fake-provider'
        self._body = body
        self.prompts: list[dict] = []

    async def stream(self, **kwargs) -> AsyncIterator[ModelChunk]:
        self.prompts.append(dict(kwargs))
        yield ModelChunk(text=self._body, done=True)


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / 'real_content.db')
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    async with engine.begin() as conn:
        await conn.execute(
            text('UPDATE relationship_state SET trust = 0.7, familiarity = 0.4 WHERE id = 1')
        )
    clock = FakeClock(local_at(23, 14, 0))
    conversation_id = await conversations.create_conversation(title='对话')
    yield {
        'engine': engine,
        'conversations': conversations,
        'relationship': relationship,
        'clock': clock,
        'agenda': AgendaStore(engine, clock=clock),
        'temporal': TemporalRitualStore(engine, clock=clock),
        'conversation_id': conversation_id,
    }
    await dispose_engine(engine)


async def _intention(rig, *, iid: str, cue: str, age_hours: float) -> None:
    created = rig['clock'].now() - timedelta(hours=age_hours)
    async with rig['engine'].begin() as conn:
        await conn.execute(
            text(
                'INSERT INTO prospective_intentions (intention_id, cue, action, due_at, '
                'status, source_evidence_id, created_at, updated_at) VALUES '
                "(:iid, :cue, '去', NULL, 'open', 'ev1', :ts, :ts)"
            ),
            {'iid': iid, 'cue': cue, 'ts': created.isoformat()},
        )


async def _speak(rig, *, model=None, silence_minutes: int = 60):
    now = rig['clock'].now()
    at = now - timedelta(minutes=silence_minutes)
    await rig['conversations'].insert_message(
        conversation_id=rig['conversation_id'],
        role='user',
        content='嗯。',
        status=MessageStatus.COMPLETE.value,
    )
    async with rig['engine'].begin() as conn:
        await conn.execute(
            text("UPDATE messages SET created_at = :ts WHERE role = 'user'"),
            {'ts': at.isoformat()},
        )
    speaker = InitiativeSpeaker(
        rig['conversations'],
        rig['relationship'],
        rig['engine'],
        clock=rig['clock'],
        agenda=rig['agenda'],
        temporal=rig['temporal'],
        intentions=ProspectiveStore(rig['engine'], clock=rig['clock']),
        model=model,
        rewrite_deadline_s=5.0,
    )
    return await speaker.maybe_speak_on_tick(last_user_message_at=at.isoformat())


async def test_rewrite_material_carries_the_real_wish(rig) -> None:
    await _intention(rig, iid='i-a', cue='想去西藏', age_hours=48)
    model = _FakeModel()
    spoken = await _speak(rig, model=model)
    assert spoken is not None
    assert spoken['initiative_id'] == 'memory.recall'
    rewrite_prompt = str(model.prompts[0]['user_text'])
    assert '这件事的真实内容' in rewrite_prompt
    assert '想去西藏' in rewrite_prompt


def test_corpus_variants_carry_no_fixed_anecdote() -> None:
    forbidden = ('那家店', '凌晨三点', '整理那个东西')
    for item in INITIATIVES:
        for variant in item.variants:
            for phrase in forbidden:
                assert phrase not in variant, (item.id, variant, phrase)


async def test_a_spoken_wish_is_marked_followed_up(rig) -> None:
    await _intention(rig, iid='i-a', cue='想去西藏', age_hours=48)
    spoken = await _speak(rig)
    assert spoken is not None and spoken['initiative_id'] == 'memory.recall'
    async with rig['engine'].connect() as conn:
        row = (
            await conn.execute(
                text('SELECT followed_up_at FROM prospective_intentions WHERE intention_id = :iid'),
                {'iid': 'i-a'},
            )
        ).first()
    assert row is not None and row[0], 'the spoken wish left no follow-up mark'


async def test_the_next_wish_gets_its_turn(rig) -> None:
    await _intention(rig, iid='i-a', cue='想去西藏', age_hours=48)
    await _intention(rig, iid='i-b', cue='想学游泳', age_hours=48)
    first = await _speak(rig)
    assert first is not None and first['initiative_id'] == 'memory.recall'
    assert first['initiative_relates_to'] == 'i-a'
    rig['clock'].advance(minutes=60)
    second = await _speak(rig)
    assert second is not None and second['initiative_id'] == 'memory.recall'
    assert second['initiative_relates_to'] == 'i-b', 'a spoken wish still blocked the next one'
