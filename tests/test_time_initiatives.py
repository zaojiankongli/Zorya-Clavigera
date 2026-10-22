"""她注意到时间（人格标尺的主动消息库，时间那一半）。

Design source: docs/persona/initiatives.json ✓ — the corpus says WHEN as well as
WHAT ✓: `time_of_day` bands ✓ and `when` windows (idle 20-45 / 45+ minutes ✓,
away 15-60 / 120+ minutes ✓, continuous work 90-180 / 180+ minutes ✓).
P-93 wired only the two launch triggers ✓, so the rest of the corpus stayed
unread ✓ -- she could greet you when the app opened and nothing else ✓.

This slice wires the three triggers that need no presence feed (Core has no
focus/idle signal ✓): clock.late ✓, idle.long ✓, relationship.neglect ✓, through
the presence pump that already runs with autonomy off ✓.

What this file pins:

- **安静二十五分钟 → 一句** ✓（**同样的安静不会重播** ✓）；
- **哪个窗口说什么** ✓（**二十分钟那档 vs 四十五分钟那档** ✓）；
- **深夜且你刚说过话 → 「十一点半了」** ✓；**白天不说** ✓；
- **一晚上只说一次** ✓（**跨过午夜还是同一晚** ✓）；
- **几天没说话 → 一句** ✓（**一次缺席一句，不是一天一句** ✓）；
- **语料的阶段闸门是真的** ✓（**新识** ✓ 没有这句 ✓）；
- **正在生成回合时不插嘴** ✓；
- **没有消息就没有「多久没说话」** ✓（**新装的那台机器** ✓）；
- **额度与冷却跨两个入口共用** ✓（**开机那句之后，冷却挡住时间那句** ✓）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.application.initiative_speaker import InitiativeSpeaker
from sora.cognition.relationship import SelfRelationshipStore
from sora.persona.initiatives import INITIATIVES
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine


def local_at(day: int, hour: int, minute: int = 0) -> datetime:
    """The UTC instant whose LOCAL wall clock reads 2026-10-`day` hour:minute.

    Built naive and converted with the machine's own zone, the way the repo's
    other local-hour tests do it: the engine reads local time through
    `astimezone()` (it is the machine she lives on ✓), so a test that wants
    "23:30" must ask the machine what 23:30 means rather than hard-code an
    offset.
    """

    return datetime(2026, 10, day, hour, minute).astimezone(UTC)


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "time-initiatives.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    clock = FakeClock(local_at(22, 9, 0))
    speaker = InitiativeSpeaker(conversations, relationship, engine, clock=clock)
    yield speaker, conversations, relationship, clock, engine
    await dispose_engine(engine)


async def _user_says(
    conversations: ConversationStore, engine, when: datetime, text_body: str = "在"
) -> None:
    """One user message, stamped with the given instant.

    `insert_message` stamps the real wall clock; the row's own time is what the
    speaker measures silence from, so the test pins it afterwards. (In the real
    app the two agree by construction: one clock, one process.)
    """

    existing = await conversations.list_conversations(limit=1)
    if existing:
        conversation_id = str(existing[0]["id"])
    else:
        conversation_id = await conversations.create_conversation(title="对话")
    message_id = await conversations.insert_message(
        conversation_id=conversation_id,
        role="user",
        content=text_body,
    )
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE messages SET created_at = :ts WHERE id = :id"),
            {"ts": when.astimezone(UTC).isoformat(), "id": message_id},
        )


async def _set_stage(engine, *, trust: float, familiarity: float) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE relationship_state SET trust = :t, familiarity = :f WHERE id = 1"),
            {"t": trust, "f": familiarity},
        )


def _emitter(events: list[tuple[str, dict]]):
    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    return emit


async def _tick(speaker, conversations, *, busy: bool = False, events=None):
    return await speaker.maybe_speak_on_tick(
        last_user_message_at=await conversations.last_user_message_at(),
        busy=busy,
        emit=_emitter(events) if events is not None else None,
    )


async def test_a_quiet_half_hour_gets_one_line(rig) -> None:
    """**安静二十五分钟** ✓ → **一句** ✓，**同一次安静不会重播** ✓。"""

    speaker, conversations, _relationship, clock, engine = rig
    await _user_says(conversations, engine, local_at(22, 9, 0))
    clock.advance(minutes=25)
    events: list[tuple[str, dict]] = []
    spoke = await _tick(speaker, conversations, events=events)
    assert spoke is not None, "the quiet half hour said nothing"
    assert spoke["initiative_id"] == "idle.bored"
    entry = next(item for item in INITIATIVES if item.id == "idle.bored")
    assert spoke["content"] in entry.variants
    # It is a real message the shell learns about the normal way.
    assert events and events[0][0] == "conversation.message"
    assert events[0][1]["content"] == spoke["content"]
    history = await conversations.history(spoke["conversation_id"], for_model=False)
    assert [m.role for m in history] == ["user", "assistant"]
    assert history[-1].content == spoke["content"]
    # Same silence, two minutes later: this episode already got its sentence.
    clock.advance(minutes=2)
    assert await _tick(speaker, conversations) is None, "the same silence was said twice"


async def test_the_window_chooses_which_idle_entry(rig) -> None:
    """**哪个窗口说什么** ✓：七十分钟走的是四十五分钟那一档 ✓。"""

    speaker, conversations, _relationship, clock, engine = rig
    # idle.poke is a 好友 line (the ruler keeps 「我要开始自言自语了啊」 for
    # someone she knows well), so the stage gate is set here too.
    await _set_stage(engine, trust=0.7, familiarity=0.4)
    await _user_says(conversations, engine, local_at(22, 9, 0))
    clock.advance(minutes=70)
    spoke = await _tick(speaker, conversations)
    assert spoke is not None
    assert spoke["initiative_id"] == "idle.poke"
    entry = next(item for item in INITIATIVES if item.id == "idle.poke")
    assert spoke["content"] in entry.variants


async def test_the_late_line_is_only_said_late(rig) -> None:
    """**白天不说** ✓；**深夜且你刚说过话** ✓ → **「十一点半了」** ✓。"""

    speaker, conversations, _relationship, clock, engine = rig
    # A weekday afternoon: silence is measured, but no trigger owns it.
    await _user_says(conversations, engine, local_at(22, 14, 55))
    clock.advance(minutes=6 * 60)  # 09:00 -> 15:00
    assert await _tick(speaker, conversations) is None, "she said a late-night line at 15:00"
    # Now it is late and the user was here twenty-five minutes ago.
    clock.advance(minutes=8 * 60 + 5)  # -> 23:05
    await _user_says(conversations, engine, clock.now())
    # She does not interject the moment you stop typing: the pause makes room.
    assert await _tick(speaker, conversations) is None, "she interjected mid-exchange"
    clock.advance(minutes=25)  # -> 23:30
    spoke = await _tick(speaker, conversations)
    assert spoke is not None, "23:30 after a quiet half hour said nothing"
    assert spoke["initiative_id"] == "work.late"
    entry = next(item for item in INITIATIVES if item.id == "work.late")
    assert spoke["content"] in entry.variants


async def test_one_night_gets_one_late_line(rig) -> None:
    """**跨过午夜还是同一晚** ✓：一晚上不说两次 ✓。"""

    speaker, conversations, _relationship, clock, engine = rig
    clock.advance(minutes=14 * 60 + 5)  # 09:00 -> 23:05
    await _user_says(conversations, engine, clock.now())
    clock.advance(minutes=25)  # -> 23:30
    first = await _tick(speaker, conversations)
    assert first is not None and first["initiative_id"] == "work.late"
    # 00:30 the next day, the exchange has been quiet 25 minutes and the
    # cooldown has passed (60 minutes) -- still the same night, so no second line.
    clock.advance(minutes=60)
    await _user_says(conversations, engine, clock.now() - timedelta(minutes=25))
    assert await _tick(speaker, conversations) is None, "the late line was said twice in one night"
    # The next night it may be said again: a new episode.
    clock.advance(minutes=23 * 60)  # 00:30 -> 23:30 the next day
    await _user_says(conversations, engine, clock.now() - timedelta(minutes=25))
    again = await _tick(speaker, conversations)
    assert again is not None and again["initiative_id"] == "work.late", (
        "the next night got no late line"
    )


async def test_days_of_quiet_get_one_sentence(rig) -> None:
    """**几天没说话 → 一句** ✓，**一次缺席一句** ✓，**你回来再走开才有下一句** ✓。"""

    speaker, conversations, _relationship, clock, engine = rig
    await _set_stage(engine, trust=0.7, familiarity=0.4)  # 挚友
    await _user_says(conversations, engine, local_at(19, 21, 0))
    # 22nd 09:00 - 19th 21:00 = 60 hours of quiet.
    spoke = await _tick(speaker, conversations)
    assert spoke is not None, "three days of quiet said nothing"
    assert spoke["initiative_id"] == "rel.cold_shoulder"
    entry = next(item for item in INITIATIVES if item.id == "rel.cold_shoulder")
    assert spoke["content"] in entry.variants
    # Two more silent days: the same absence does not get a second sentence.
    clock.advance(minutes=2 * 24 * 60)
    assert await _tick(speaker, conversations) is None, "one absence got two sentences"
    # The user comes back, then goes quiet for three days again: a new absence.
    await _user_says(conversations, engine, clock.now())
    clock.advance(minutes=3 * 24 * 60)
    again = await _tick(speaker, conversations)
    assert again is not None, "a new absence said nothing"
    assert again["initiative_id"] == "rel.cold_shoulder"


async def test_an_absence_is_not_an_idle_line(rig) -> None:
    """**一天不说话不是「有点安静」** ✓：idle 的窗口有上限 ✓，缺席归 neglect ✓。"""

    speaker, conversations, _relationship, clock, engine = rig
    await _set_stage(engine, trust=0.7, familiarity=0.4)
    await _user_says(conversations, engine, local_at(22, 9, 0))
    clock.advance(minutes=24 * 60)  # 23rd 09:00 - 22nd 09:00 = 24 hours
    assert await _tick(speaker, conversations) is None, "a day of quiet read as 'a bit quiet'"


async def test_a_stranger_gets_no_quiet_line(rig) -> None:
    """**语料的阶段闸门是真的** ✓：**新识** ✓ 没有这句 ✓。"""

    speaker, conversations, _relationship, clock, engine = rig
    await _set_stage(engine, trust=0.0, familiarity=0.0)  # 新识
    await _user_says(conversations, engine, local_at(22, 9, 0))
    clock.advance(minutes=25)
    assert await _tick(speaker, conversations) is None, "a stranger got a familiar line"


async def test_she_does_not_walk_over_a_running_turn(rig) -> None:
    """**正在生成回合时不插嘴** ✓。"""

    speaker, conversations, _relationship, clock, engine = rig
    await _user_says(conversations, engine, local_at(22, 9, 0))
    clock.advance(minutes=25)
    assert await _tick(speaker, conversations, busy=True) is None, "she talked over the turn"
    assert await _tick(speaker, conversations, busy=False) is not None


async def test_a_fresh_install_has_no_silence_to_measure(rig) -> None:
    """**没有消息就没有「多久没说话」** ✓（**第一次见面那句归开机** ✓）。"""

    speaker, conversations, _relationship, clock, _engine = rig
    assert await conversations.last_user_message_at() is None
    clock.advance(minutes=120)
    assert await _tick(speaker, conversations) is None


async def test_the_cost_policy_is_shared_by_both_entrances(rig) -> None:
    """**额度与冷却跨两个入口共用** ✓：开机那句之后，时间那句被冷却挡住 ✓。"""

    speaker, conversations, _relationship, clock, engine = rig
    opened = await speaker.maybe_speak()  # first launch -> boot.first
    assert opened is not None and opened["initiative_id"] == "boot.first"
    await _user_says(conversations, engine, clock.now())
    clock.advance(minutes=25)
    assert await _tick(speaker, conversations) is None, "the cooldown did not cover the tick path"
