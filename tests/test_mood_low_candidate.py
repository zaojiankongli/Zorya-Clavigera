"""她说自己不好受，她过一会儿会回来问一句（P-130 / emotion.user_low）。

标尺里 `mood.low` 挂在 `emotion.user_low` 上 ✓，台词是「你今天话很少。不想说就算了，
我在这儿。」✓——一句**观察**，不是一句**诊断** ✓。

这一片让两个事实同时为真才说 ✓：

- **人真的说过** ✓：`appraisals` 里 `perspective = 'explicit_user'` 且 pleasantness
  为负的行 ✓（那是从他的**原话**记下来的 ✓，不是模型猜的心情 ✓）；
- **这一天真的安静** ✓：`interaction_load` 是 low band ✓。没有这一半，「你今天话很少」
  会对一个聊了一整天的人说 ✗——那正是标尺禁止的读心 ✗。

还有两条时间纪律 ✓：那句陈述至少要**过了 30 分钟** ✓（她的回复已经回应过它 ✓，
紧接着再安慰一句是通知不是察觉 ✓）；只在**最近 6 小时**里找 ✓（昨天晚上的难过不该
今天被当成新的翻出来 ✓）。

本文件钉住：

- 两小时前说过难过 + 安静的一天 → 说 `mood.*` ✓；
- 同样的陈述 + **聊了一整天** → 不说 ✓（负对照：读心就是从这里进来的）；
- 陈述才过 5 分钟 → 还不说 ✓；
- 没有负面陈述 → 不说 ✓；
- 同一句只说一次 ✓。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore, MessageStatus
from sora.application.initiative_speaker import (
    MOOD_LOOKBACK_HOURS,
    MOOD_MIN_AGE_MINUTES,
    MOOD_NEGATIVE_MAX,
    InitiativeSpeaker,
)
from sora.cognition.emotion import AppraisalEmotionStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.ports.clock import FakeClock
from sora.presence.agenda import AgendaStore
from sora.presence.energy import EnergyStore
from sora.presence.temporal import TemporalRitualStore
from sora.store import apply_migrations, create_engine, dispose_engine


def local_at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, 23, hour, minute).astimezone(UTC)


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "mood-low.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE relationship_state SET trust = 0.7, familiarity = 0.4 WHERE id = 1")
        )
    clock = FakeClock(local_at(22, 40))
    energy = EnergyStore(engine, clock=clock)
    emotion = AppraisalEmotionStore(engine)
    speaker = InitiativeSpeaker(
        conversations,
        relationship,
        engine,
        clock=clock,
        agenda=AgendaStore(engine, clock=clock),
        temporal=TemporalRitualStore(engine, clock=clock),
        energy=energy,
        emotion=emotion,
    )
    conversation_id = await conversations.create_conversation(title="对话")
    yield {
        "engine": engine,
        "conversations": conversations,
        "speaker": speaker,
        "clock": clock,
        "conversation_id": conversation_id,
    }
    await dispose_engine(engine)


async def _affect(rig, *, hours_ago: float, pleasantness: float = -0.7) -> str:
    recorded = rig["clock"].now() - timedelta(hours=hours_ago)
    appraisal_id = f"a-{int(hours_ago * 60)}"
    async with rig["engine"].begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO appraisals (appraisal_id, event_ref, perspective, novelty, "
                "pleasantness, goal_congruence, agency, controllability, certainty, "
                "trust_implication, meaning, confidence, created_at) VALUES "
                "(:id, 'e1', 'explicit_user', 0.5, :p, :g, 'user', 0.8, 0.9, 0.0, "
                "'用户明确表达了负感受', 0.85, :ts)"
            ),
            {
                "id": appraisal_id,
                "p": pleasantness,
                "g": pleasantness * 0.5,
                "ts": recorded.isoformat(),
            },
        )
    return appraisal_id


async def _fill_today(rig, *, messages: int) -> None:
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
    return await rig["speaker"].maybe_speak_on_tick(
        last_user_message_at=at.isoformat(),
    )


async def test_a_quiet_sad_day_brings_her_back_to_it(rig) -> None:
    await _affect(rig, hours_ago=2)
    spoken = await _speak(rig)
    assert spoken is not None
    assert spoken["initiative_id"].startswith("mood.low"), spoken["initiative_id"]
    assert spoken["initiative_reason"]
    assert spoken["initiative_wanted_outcome"]
    assert spoken["initiative_relates_to"] is None


async def test_a_chatty_day_is_not_called_quiet(rig) -> None:
    """Negative control: the literal line claims "you have said very little"."""

    await _affect(rig, hours_ago=2)
    await _fill_today(rig, messages=40)
    spoken = await _speak(rig)
    assert spoken is not None
    assert not spoken["initiative_id"].startswith("mood.low"), (
        "she called a chatty day quiet; the interaction-load gate is the point"
    )


async def test_a_statement_from_five_minutes_ago_is_not_a_recollection(rig) -> None:
    await _affect(rig, hours_ago=5 / 60)
    spoken = await _speak(rig)
    assert spoken is not None
    assert not spoken["initiative_id"].startswith("mood.low")


async def test_a_positive_statement_is_not_a_reason_to_comfort(rig) -> None:
    await _affect(rig, hours_ago=2, pleasantness=0.7)
    spoken = await _speak(rig)
    assert spoken is not None
    assert not spoken["initiative_id"].startswith("mood.low")


async def test_the_same_statement_is_comforted_once(rig) -> None:
    await _affect(rig, hours_ago=2)
    first = await _speak(rig)
    assert first is not None and first["initiative_id"].startswith("mood.low")
    rig["clock"].advance(minutes=60)
    second = await _speak(rig)
    assert second is not None
    assert not second["initiative_id"].startswith("mood.low"), (
        "the same unhappy statement was comforted twice; episode dedupe failed"
    )


def test_the_time_and_polarity_constants_are_declared() -> None:
    assert MOOD_MIN_AGE_MINUTES == 30
    assert MOOD_LOOKBACK_HOURS == 6
    assert MOOD_NEGATIVE_MAX < 0