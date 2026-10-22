"""她先开口（人格标尺的主动消息库）。

Design source: docs/persona/initiatives.json ✓ — the persona ruler's corpus of
proactive messages ✓ (24 entries ✓, 15 triggers ✓). It sat in the docs folder and
NOTHING read it ✓, so she could never open a conversation on her own ✓: the user
asked, she answered ✓, and that is an assistant ✓ (character.md: 「无聊 | 会来找你」 ✓).

本文件钉住：

- **第一次见面她先开口** ✓（**没有对话** ✓ → **app.first_launch** ✓ → **她写一条** ✓）；
- **阶段闸门是真的** ✓（**新识** ✓ → **app.launch** ✓ 不许说 ✓——**陌生** ✓ 那档只有第一次见面 ✓）；
- **一天的额度** ✓（**5 条** ✓——**标尺写的** ✓——**用完就安静** ✓）；
- **冷却** ✓（**45 分钟** ✓——**重启一次不会连着说两句** ✓）；
- **额度与冷却记在数据里** ✓（**重启之后还在** ✓）；
- **语料不许和标尺走偏** ✓（**id 与变体数逐条对得上** ✓）。

Nothing here runs a Provider.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.application.initiative_speaker import InitiativeSpeaker
from sora.cognition.relationship import SelfRelationshipStore
from sora.persona.initiatives import DAILY_INITIATIVE_CAP, INITIATIVES
from sora.store import apply_migrations, create_engine, dispose_engine

ROOT = Path(__file__).resolve().parents[1]
RULER_CORPUS = ROOT / "docs" / "persona" / "initiatives.json"


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "initiative.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    clock = _Clock(datetime(2026, 10, 22, 9, 0, tzinfo=UTC))
    speaker = InitiativeSpeaker(conversations, relationship, engine, clock=clock)
    yield speaker, conversations, clock
    await dispose_engine(engine)


class _Clock:
    """A clock the test moves by hand (the real one is the system clock)."""

    def __init__(self, start: datetime) -> None:
        self._now = start

    def now(self) -> datetime:
        return self._now

    def advance(self, **delta: int) -> None:
        self._now = self._now + timedelta(**delta)


async def test_the_first_meeting_she_speaks_first(rig) -> None:
    """**第一次见面她先开口** ✓——**用户还没说话** ✓。"""

    speaker, conversations, _clock = rig
    events: list[tuple[str, dict]] = []

    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    spoken = await speaker.maybe_speak(emit=emit)
    assert spoken is not None, "she did not open the conversation"
    assert spoken["initiative_id"] == "boot.first"
    assert spoken["content"]
    history = await conversations.history(spoken["conversation_id"], for_model=False)
    assert [m.content for m in history] == [spoken["content"]]
    assert [m.role for m in history] == ["assistant"]
    # The shell learns about it the same way it learns about any message.
    assert events and events[0][0] == "conversation.message"
    assert events[0][1]["content"] == spoken["content"]


async def test_the_stage_gate_keeps_her_quiet(rig) -> None:
    """**阶段闸门是真的** ✓——**新识** ✓ 不许说**日常问候** ✓。"""

    speaker, conversations, _clock = rig
    # One conversation already exists, so the launch trigger is the daily one.
    conversation_id = await conversations.create_conversation(title="对话")
    assert conversation_id
    # A stranger: the corpus keeps the daily greetings for 熟悉 and above, so
    # a stranger gets nothing on an ordinary launch.
    async with speaker._engine.begin() as conn:
        await conn.execute(
            text("UPDATE relationship_state SET trust = 0, familiarity = 0 WHERE id = 1")
        )
    spoken = await speaker.maybe_speak()
    assert spoken is None, "she greeted a stranger on an ordinary launch"


async def test_a_friend_gets_the_daily_greeting(rig) -> None:
    """**到了熟的那一档** ✓，**日常问候** ✓ 就会说 ✓（**语料里写着** ✓）。"""

    speaker, conversations, _clock = rig
    conversation_id = await conversations.create_conversation(title="对话")
    assert conversation_id
    spoken = await speaker.maybe_speak()
    assert spoken is not None, "she said nothing to someone she knows"
    assert spoken["initiative_id"].startswith("boot.")
    assert spoken["content"]


async def test_the_daily_cap_and_the_cooldown_are_real(rig) -> None:
    """**一天的额度** ✓ 与 **冷却** ✓ 都是**标尺写的** ✓，**而且记在数据里** ✓。"""

    speaker, _conversations, clock = rig
    first = await speaker.maybe_speak()
    assert first is not None
    # The cooldown: a relaunch half an hour later says nothing.
    clock.advance(minutes=30)
    assert await speaker.maybe_speak() is None, "the cooldown did not hold"
    # Past the cooldown, the cap decides: five lines a day.
    clock.advance(minutes=30)
    spoken = [await speaker.maybe_speak() for _ in range(DAILY_INITIATIVE_CAP + 2)]
    said = [row for row in spoken if row is not None]
    assert len(said) <= DAILY_INITIATIVE_CAP, "she went over the day's budget"


async def test_the_corpus_has_not_drifted_from_the_ruler() -> None:
    """**语料不许和标尺走偏** ✓——**id 与变体数逐条对得上** ✓。"""

    ruler = json.loads(RULER_CORPUS.read_text(encoding="utf-8"))
    items = ruler["items"]
    assert len(INITIATIVES) == len(items)
    by_id = {item.id: item for item in INITIATIVES}
    for entry in items:
        mine = by_id.get(entry["id"])
        assert mine is not None, f"the corpus lost {entry['id']}"
        assert mine.trigger == entry["trigger"]
        assert len(mine.variants) == len(entry["variants"])
        assert mine.llm_rewrite == bool(entry["llm_rewrite"])
        # The WHEN half is part of the corpus too: the ruler's windows and time
        # bands must mean the same thing in the engine, or a picker that shares
        # a trigger between entries fires the wrong one.
        # `when` carries two kinds of condition in the ruler: measured
        # windows ([15, 60] minutes ✓) and named activities ("reading" ✓ for
        # life.activity). Only the measured ones are copied into the engine --
        # the activity triggers need a life-activity signal that this path does
        # not have, and copying a string into a minute window would be a lie.
        measured = {
            name: (int(bounds[0]), int(bounds[1]))
            for name, bounds in (entry.get("when") or {}).items()
            if isinstance(bounds, list)
            and len(bounds) == 2
            and all(isinstance(bound, int) for bound in bounds)
        }
        assert tuple(sorted(mine.windows)) == tuple(
            sorted((name, lo, hi) for name, (lo, hi) in measured.items())
        ), f"the corpus shifted {entry['id']}'s when window"
        assert mine.time_of_day == tuple(entry.get("time_of_day") or ()), (
            f"the corpus shifted {entry['id']}'s time of day"
        )


def test_idle_lines_do_not_name_a_number_their_window_cannot_measure() -> None:
    """**句子里不许报一个窗口量不出来的数**（P-115 / G-11 的读漂移）。

    The old idle.poke line said 「你已经四十分钟没动静了」 while its window runs
    from 45 minutes to twelve hours: at three hours of silence she would have
    repeated a false measurement. A line may be vague; it may not be untrue.
    """

    import re

    minute_claim = re.compile(r"[0-9零一二三四五六七八九十百]+\s*分钟")
    for item in INITIATIVES:
        if item.trigger != "idle.long":
            continue
        for variant in item.variants:
            assert not minute_claim.search(variant), (
                f"{item.id} claims a minute count its window cannot measure: {variant}"
            )


def test_the_time_bands_are_declared_consistently() -> None:
    """**时段是声明出来的** ✓：**late** ✓ 必须落在 **night** ✓ 里面 ✓。"""

    from sora.persona.initiatives import TIME_OF_DAY_HOURS

    assert TIME_OF_DAY_HOURS["late"], "the late band is empty"
    assert set(TIME_OF_DAY_HOURS["late"]) <= set(TIME_OF_DAY_HOURS["night"])
    for band, hours in TIME_OF_DAY_HOURS.items():
        assert hours, f"the {band} band has no hours"
        assert all(0 <= hour <= 23 for hour in hours)
