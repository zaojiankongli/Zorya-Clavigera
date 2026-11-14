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

import pytest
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

# ---------------------------------------------------------------------------
# P-244: 「她今天一句话都没说」 has a reason that can be read back.
#
# Before this, every declining branch returned None and wrote nothing, so the
# only surviving evidence was the absence of a message -- indistinguishable
# between "the stage forbade it", "the cap was spent", "the cooldown held",
# "the corpus has nothing for this hour", and "the app was never open".


async def _state_row(speaker) -> dict:
    async with speaker._engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT value FROM app_meta WHERE key = :k"),
                {"k": speaker.STATE_KEY},
            )
        ).first()
    return json.loads(row[0]) if row else {}


async def test_a_blocked_greeting_says_which_gate_blocked_it(rig) -> None:
    """The stage gate declines: the reason is written, not inferred."""

    speaker, conversations, _clock = rig
    assert await conversations.create_conversation(title="对话")
    async with speaker._engine.begin() as conn:
        await conn.execute(
            text("UPDATE relationship_state SET trust = 0, familiarity = 0 WHERE id = 1")
        )
    assert await speaker.maybe_speak() is None

    state = await _state_row(speaker)
    assert state["silence_last"]["reason"] == "no_entry", state.get("silence_last")
    assert state["silence_last"]["trigger"] == "app.launch"
    assert state["silence"]["no_entry"] == 1


async def test_the_cooldown_is_the_reason_not_the_cap(rig) -> None:
    """Two different gates, two different words: the repair differs."""

    speaker, _conversations, clock = rig
    assert await speaker.maybe_speak() is not None
    clock.advance(minutes=30)  # inside the cooldown
    assert await speaker.maybe_speak() is None

    state = await _state_row(speaker)
    assert state["silence_last"]["reason"] == "cooldown", state.get("silence_last")


async def test_a_blocked_line_writes_neither_a_conversation_nor_a_message(rig) -> None:
    """播出前过滤拦下的主动开口：会话与消息都不写，只留一条 filtered。

    「不入会话、不入记忆」是过滤这一层的承诺；只断言理由表里有 filtered 的话，
    一个仍然把句子写进会话的实现照样全绿。
    """

    speaker, conversations, clock = rig
    now = clock.now()
    result = await speaker._send_or_record(
        item=None,
        line="你不需要别人，有我就够了。",
        record_only=False,
        now=now,
        day=now.date().isoformat(),
        relates_to=None,
        expires_at=now,
    )
    assert result is None
    assert await conversations.list_conversations(limit=5) == []
    report = await speaker.silence_report(now)
    assert {"reason": "filtered", "count": 1} in report["reasons"]


async def test_repeating_the_same_silence_is_not_counted_again(rig) -> None:
    """The pump ticks every 60 s; a standing condition is not 480 decisions.

    Counted naively, one quiet morning buries the two real transitions of the
    day under hundreds of identical rows, and the tally stops meaning "how
    often did she reconsider".
    """

    speaker, _conversations, clock = rig
    assert await speaker.maybe_speak() is not None
    for _ in range(6):
        clock.advance(minutes=1)
        assert await speaker.maybe_speak() is None

    state = await _state_row(speaker)
    assert state["silence"]["cooldown"] == 1, state.get("silence")
    # The timestamp still moves: "still the same reason" is current information
    # even when it is not a new one. It refreshes at most every
    # SILENCE_REFRESH_SECONDS (5 min), so six 1-minute ticks cross one refresh.
    assert state["silence_last"]["since"] < state["silence_last"]["at"]


async def test_standing_silence_refreshes_the_timestamp_at_most_every_five_minutes(rig) -> None:
    """逐分钟刷新 ``at`` 会让一个 standing condition 变成每分钟一次的持久写入。"""

    speaker, _conversations, clock = rig
    assert await speaker.maybe_speak() is not None
    clock.advance(minutes=1)
    assert await speaker.maybe_speak() is None
    first = (await _state_row(speaker))["silence_last"]["at"]

    clock.advance(minutes=1)
    assert await speaker.maybe_speak() is None
    assert (await _state_row(speaker))["silence_last"]["at"] == first

    clock.advance(minutes=4)
    assert await speaker.maybe_speak() is None
    refreshed = (await _state_row(speaker))["silence_last"]["at"]
    assert refreshed > first


async def test_a_changed_reason_counts_as_a_new_decision(rig) -> None:
    """The cap runs out while the cooldown had been the reason: 2 transitions."""

    speaker, _conversations, clock = rig
    first = await speaker.maybe_speak()
    assert first is not None
    clock.advance(minutes=30)
    assert await speaker.maybe_speak() is None  # cooldown
    clock.advance(minutes=30)
    # Spend the rest of the day's allowance.
    for _ in range(DAILY_INITIATIVE_CAP):
        await speaker.maybe_speak()
        clock.advance(minutes=46)

    state = await _state_row(speaker)
    assert state["silence"]["cooldown"] == 1
    assert state["silence"]["daily_cap"] == 1, state.get("silence")


async def test_the_tick_records_why_she_stayed_quiet(rig) -> None:
    """The presence pump's own gates carry their reason too."""

    speaker, _conversations, clock = rig
    assert await speaker.maybe_speak_on_tick(last_user_message_at=None) is None
    state = await _state_row(speaker)
    assert state["silence_last"]["reason"] == "no_user_message"

    assert (
        await speaker.maybe_speak_on_tick(
            last_user_message_at=clock.now().isoformat(), busy=True
        )
        is None
    )
    state = await _state_row(speaker)
    assert state["silence_last"]["reason"] == "busy"


async def test_an_unknown_silence_reason_is_refused(rig) -> None:
    """A closed vocabulary that accepted anything could not be counted."""

    speaker, _conversations, clock = rig
    with pytest.raises(ValueError):
        await speaker._note_silence(
            reason="because I felt like it", day="2026-10-22", now=clock.now()
        )


def test_the_silence_vocabulary_covers_the_picker_and_the_speaker() -> None:
    """One closed set, declared once, in two layers that must agree."""

    from sora.application.initiative_speaker import InitiativeSpeaker
    from sora.persona.initiatives import SUPPRESSION_REASONS

    assert set(SUPPRESSION_REASONS) <= set(InitiativeSpeaker.SILENCE_REASONS)
    assert len(set(InitiativeSpeaker.SILENCE_REASONS)) == len(
        InitiativeSpeaker.SILENCE_REASONS
    ), "重复的理由会让计数按位置而不是按原因分组"


def test_explain_pick_agrees_with_pick_initiative() -> None:
    """The explained picker and the plain one are one decision, not two."""

    from sora.persona.initiatives import explain_pick, pick_initiative

    cases = [
        ("app.first_launch", "陌生", {}),
        ("app.launch", "新识", {}),
        ("app.launch", "朋友", {"current_hour": 9}),
        ("clock.late", "朋友", {"current_hour": 23, "signal": None}),
    ]
    for trigger, stage, kwargs in cases:
        plain = pick_initiative(trigger, stage, **kwargs)
        item, line, reason = explain_pick(trigger, stage, **kwargs)
        assert plain == (None if item is None else (item, line))
        # Exactly one side carries a value.
        assert (item is None) != (reason is None), (trigger, stage, reason)


def test_the_picker_and_the_explainer_never_disagree_on_the_cap() -> None:
    """A property over the cap boundary, where an off-by-one would hide."""

    from sora.persona.initiatives import explain_pick, pick_initiative

    for used in range(0, 8):
        plain = pick_initiative(
            "app.launch", "朋友", used_today=used, current_hour=9, daily_cap=5
        )
        item, _line, reason = explain_pick(
            "app.launch", "朋友", used_today=used, current_hour=9, daily_cap=5
        )
        assert (plain is not None) == (item is not None)
        if plain is None:
            assert reason == "daily_cap", (used, reason)

async def test_the_silence_report_is_a_pure_read(rig) -> None:
    """Reading twice changes nothing: the report never writes."""

    speaker, _conversations, clock = rig
    assert await speaker.maybe_speak() is not None
    clock.advance(minutes=5)
    assert await speaker.maybe_speak() is None  # cooldown

    first = await speaker.silence_report()
    second = await speaker.silence_report()
    assert first == second, "the report moved the row it was reading"
    assert first["reasons"] == [{"reason": "cooldown", "count": 1}]
    assert first["last"]["reason"] == "cooldown"
    assert first["spoken_today"] == 1


async def test_yesterdays_reasons_are_not_reported_as_todays(rig) -> None:
    """A stale row must say so, not be relabelled as today's.

    The panel's whole job is "why today", so silently reusing yesterday's tally
    would answer a question about a day that has not happened yet.
    """

    speaker, _conversations, clock = rig
    assert await speaker.maybe_speak() is not None
    clock.advance(minutes=5)
    assert await speaker.maybe_speak() is None

    clock.advance(days=1, hours=9)
    report = await speaker.silence_report()
    assert report["reasons"] == []
    assert report["last"] is None
    assert report["spoken_today"] == 0
    assert report["recorded_day"] != report["day"], "旧记录丢了归属日期"


async def test_the_report_orders_common_causes_first(rig) -> None:
    """The most frequent reason reads first, ties broken by name."""

    speaker, _conversations, clock = rig
    now = clock.now()
    day = now.date().isoformat()
    # Two cooldowns separated by a cap, then a cooldown again: cooldown 2, cap 1.
    for reason in ("cooldown", "daily_cap", "cooldown"):
        await speaker._note_silence(reason=reason, day=day, now=now)
    report = await speaker.silence_report()
    assert [row["reason"] for row in report["reasons"]] == ["cooldown", "daily_cap"]
    assert report["reasons"][0]["count"] == 2


def test_the_report_shape_is_documented_by_its_own_fields() -> None:
    """Every reason the report can emit belongs to the declared vocabulary."""

    from sora.application.initiative_speaker import InitiativeSpeaker

    assert InitiativeSpeaker.SILENCE_REASONS, "没有词汇表的报告没法分组"
    assert "cooldown" in InitiativeSpeaker.SILENCE_REASONS
    assert "daily_cap" in InitiativeSpeaker.SILENCE_REASONS
    assert "no_trigger" in InitiativeSpeaker.SILENCE_REASONS
    assert "busy" in InitiativeSpeaker.SILENCE_REASONS


async def test_a_silence_note_keeps_what_a_concurrent_writer_committed(rig) -> None:
    """沉默记录只合并 silence 字段，整行覆盖会抹掉同一行上的发言计数。

    tick 在顶部读一次行，随后 await 阶段与候选来源；欢迎回来的问候可以在
    这些 await 之间提交 count / last / episodes。这里用真实写入复现那个顺序：
    先说一句、再提交一个 episode 标记、最后记一条沉默——三者必须同时留在行里。
    """

    speaker, _conversations, clock = rig
    assert await speaker.maybe_speak() is not None
    state = await speaker._state()
    state["episodes"] = {"presence.return": "return:2026-10-22"}
    await speaker._save(state)

    day = clock.now().astimezone().date().isoformat()
    await speaker._note_silence(reason="busy", day=day, now=clock.now())

    row = await _state_row(speaker)
    assert row["count"] == 1, "沉默记录把发言计数清零了"
    assert row["last"], "沉默记录丢掉了最后一次发言的时刻"
    assert row["episodes"] == {"presence.return": "return:2026-10-22"}, (
        "沉默记录丢掉了已经说过的 episode 标记"
    )
    assert row["silence_last"]["reason"] == "busy"


async def test_a_suppressed_candidate_is_the_reason_when_the_clock_is_silent(rig) -> None:
    """候选被配额压住、时钟又没有命名触发时，沉默的理由是那次真实的抑制。

    沉默 13 小时落在 idle 窗口（12 小时）之外、neglect 窗口（48 小时）之内，
    时钟不命名任何触发；但一个到期的约定被每日配额压住了。面板要读到
    「今天说得已经够多」，而「这一刻没有理由开口」会把真实原因藏起来。
    """

    from sora.presence.agenda import AgendaStore

    speaker, _conversations, clock = rig
    now = clock.now()
    engine = speaker._engine
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO prospective_intentions (intention_id, cue, action, due_at, "
                "status, source_evidence_id, created_at, updated_at) VALUES "
                "(:iid, '整理那个东西', '整理', :due, 'open', 'ev1', :ts, :ts)"
            ),
            {
                "iid": "i1",
                "due": (now - timedelta(days=1)).isoformat(),
                "ts": now.isoformat(),
            },
        )
        # 配额已经用完：直接写事实库，与重启后读到的形状一致。
        await conn.execute(
            text(
                "INSERT INTO app_meta (key, value) VALUES (:k, :v) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
            ),
            {
                "k": speaker.STATE_KEY,
                "v": json.dumps(
                    {"day": now.astimezone().date().isoformat(), "count": 99,
                     "last": None, "episodes": {}}
                ),
            },
        )
    with_agenda = InitiativeSpeaker(
        speaker._conversations,
        speaker._relationship,
        engine,
        clock=clock,
        agenda=AgendaStore(engine, clock=clock),
    )
    quiet_since = (now - timedelta(minutes=780)).isoformat()
    assert await with_agenda.maybe_speak_on_tick(last_user_message_at=quiet_since) is None

    state = await _state_row(with_agenda)
    assert state["silence_last"]["reason"] == "daily_cap", state.get("silence_last")
    assert state["silence"]["daily_cap"] == 1


def test_every_silence_reason_has_words_on_the_page() -> None:
    """Core 的闭词汇逐个在壳侧有中文文案；漏一个就会静默落进通用兜底句。"""

    import re as _re

    source = (ROOT / "shell" / "src" / "composables" / "useCompanion.ts").read_text(
        encoding="utf-8"
    )
    mapping = source.split("initiativeSilenceText", 1)[1].split("})[reason]", 1)[0]
    translated = set(_re.findall(r"^\s+([a-z_]+):", mapping, _re.M))
    missing = sorted(set(InitiativeSpeaker.SILENCE_REASONS) - translated)
    assert not missing, f"这些沉默原因在页面上没有文案: {missing}"

async def test_the_lock_cap_recheck_gives_up_the_line_when_the_day_is_filled(rig) -> None:
    """锁内复核：另一入口把当日额度用满时，这一句放弃且不入库。

    compose 期间另一个入口 commit 的竞态无法从外部复现（窗口是几个 await），
    这里直接驱动 _write：先把计数写成 cap - 0（已满），再发一次 _write，
    断言没有消息行、沉默理由是 cap_recheck、episode 标记未持久化。
    """

    speaker, conversations, clock = rig
    now = clock.now()
    day = now.astimezone().date().isoformat()
    await conversations.create_conversation(title="对话")
    # 当日额度已满（与另一个入口 commit 后的状态一致）。
    async with speaker._engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO app_meta (key, value) VALUES (:k, :v) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
            ),
            {
                "k": speaker.STATE_KEY,
                "v": json.dumps(
                    {
                        "day": day,
                        "count": DAILY_INITIATIVE_CAP,
                        "last": now.isoformat(),
                        "episodes": {},
                    }
                ),
            },
        )
    item = next(i for i in INITIATIVES if i.id == "boot.first")
    spoken = await speaker._write(
        item=item,
        line="（这一句应该被锁内复核放弃）",
        emit=None,
        now=now,
        day=day,
        episodes={"clock.late": "2026-10-22"},
    )
    assert spoken is None, "额度用满后锁内复核没有拦下这一句"

    from sqlalchemy import text as sql_text

    async with speaker._engine.connect() as conn:
        rows = (
            await conn.execute(
                sql_text("SELECT COUNT(*) FROM messages WHERE produced_by = 'initiative'")
            )
        ).scalar()
    assert rows == 0, "被放弃的一句不该进对话"

    state = await speaker._state()
    assert state["silence_last"]["reason"] == "cap_recheck", state.get("silence_last")
    assert state.get("episodes") == {}, "没有说出口的 episode 标记不持久化"


async def test_the_lock_cap_recheck_speaks_when_the_day_still_has_room(rig) -> None:
    """锁内复核的正对照：额度没用满时这一句照常入库并计数。"""

    speaker, conversations, clock = rig
    now = clock.now()
    day = now.astimezone().date().isoformat()
    await conversations.create_conversation(title="对话")
    item = next(i for i in INITIATIVES if i.id == "boot.first")
    spoken = await speaker._write(
        item=item,
        line="（正常的一句）",
        emit=None,
        now=now,
        day=day,
        episodes={"clock.late": "2026-10-22"},
    )
    assert spoken is not None, "额度有余量时这一句照常说出口"
    state = await speaker._state()
    assert state["count"] == 1, "锁内复核后的计数更新正常发生"



# --- 学习式作息：休息谷里自主 tick 不开口 --------------------------------------


class _Rhythm:
    def __init__(self, phase: str) -> None:
        self._phase = phase

    async def phase(self, now) -> str:  # type: ignore[no-untyped-def]
        return self._phase


async def test_the_learned_valley_keeps_the_tick_quiet(rig) -> None:
    speaker, _conversations, clock = rig
    valley_speaker = InitiativeSpeaker(
        speaker._conversations,
        speaker._relationship,
        speaker._engine,
        clock=clock,
        rhythm=_Rhythm("valley"),
    )
    assert (
        await valley_speaker.maybe_speak_on_tick(
            last_user_message_at=clock.now().isoformat()
        )
        is None
    )
    state = await _state_row(valley_speaker)
    assert state["silence_last"]["reason"] == "user_valley"


async def test_unknown_and_active_rhythm_do_not_gate_the_tick(rig) -> None:
    speaker, _conversations, clock = rig
    for phase in ("unknown", "active"):
        rhythmic = InitiativeSpeaker(
            speaker._conversations,
            speaker._relationship,
            speaker._engine,
            clock=clock,
            rhythm=_Rhythm(phase),
        )
        await rhythmic.maybe_speak_on_tick(last_user_message_at=clock.now().isoformat())
        state = await _state_row(rhythmic)
        assert (state.get("silence_last") or {}).get("reason") != "user_valley"


def test_the_runtime_wires_rhythm_into_speaker_and_consolidation() -> None:
    source = (ROOT / "core" / "src" / "sora" / "app.py").read_text(encoding="utf-8")
    construction = source.split("speaker = InitiativeSpeaker(", 1)[1].split("\n    )", 1)[0]
    assert "rhythm=rhythm" in construction
    assert "consolidation_due(phase" in source
    assert "maybe_induct_from_assertions()" in source


# --- 送出前复核：确定性重复拦截（Starlit 借题） ---------------------------------


def test_the_repeat_detector_separates_punctuation_variants_from_distinct_lines() -> None:
    """阈值用真实语料量过：不同变体最大 containment 0.60，标点变体 1.00。"""

    from sora.application.initiative_speaker import _is_repeat

    assert _is_repeat("你回来了。今天挺晚。", "你回来了，今天挺晚")
    assert _is_repeat("早啊。我今天起得挺早。", "早啊，我今天起得挺早")
    assert _is_repeat("早。", "早。")
    assert not _is_repeat("早。", "早啊。我今天起得挺早。")
    assert not _is_repeat("", "你回来了。")
    # 语料里真实存在的两条不同变体（实测 containment 0.60），都必须可以说。
    assert not _is_repeat("回来了？我还以为你去吃饭了。", "我还以为你今天不回来了。")


async def test_a_repeated_line_is_not_sent_and_not_counted(rig) -> None:
    """同一句话第二次送出被拦截：不写入、不占额度、沉默原因可查。"""

    speaker, conversations, clock = rig
    item = next(e for e in INITIATIVES if e.id == "boot.first")
    line = item.variants[0]
    now = clock.now()
    day = now.date().isoformat()
    first = await speaker._write(
        item=item, line=line, emit=None, now=now, day=day, episodes={}
    )
    assert first is not None
    second = await speaker._write(
        item=item, line=line, emit=None, now=now, day=day, episodes={}
    )
    assert second is None, "同一句话又说了一次"
    history = await conversations.history(first["conversation_id"])
    assert len(history) == 1
    state = await _state_row(speaker)
    assert state["count"] == 1, "被拦截的句子占了当日额度"
    assert state["silence_last"]["reason"] == "repeat"


async def test_a_user_message_moves_the_conversation_past_the_repeat(rig) -> None:
    """用户开口之后，同一句话是合法的新 episode（新一晚、新一次缺席）。"""

    speaker, conversations, clock = rig
    item = next(e for e in INITIATIVES if e.id == "boot.first")
    line = item.variants[0]
    now = clock.now()
    first = await speaker._write(
        item=item, line=line, emit=None, now=now, day=now.date().isoformat(), episodes={}
    )
    assert first is not None
    await conversations.insert_message(
        conversation_id=first["conversation_id"],
        role="user",
        content="我回来了。",
        status="complete",
    )
    again = await speaker._write(
        item=item, line=line, emit=None, now=now, day=now.date().isoformat(), episodes={}
    )
    assert again is not None, "用户开口后的同一句话被误拦"


async def test_a_line_older_than_the_window_does_not_block(rig) -> None:
    speaker, conversations, clock = rig
    item = next(e for e in INITIATIVES if e.id == "boot.first")
    line = item.variants[0]
    now = clock.now()
    first = await speaker._write(
        item=item, line=line, emit=None, now=now, day=now.date().isoformat(), episodes={}
    )
    assert first is not None
    old = (now - timedelta(hours=73)).isoformat()
    async with speaker._engine.begin() as conn:
        await conn.execute(
            text("UPDATE messages SET created_at = :ts WHERE id = :id"),
            {"ts": old, "id": first["message_id"]},
        )
    again = await speaker._write(
        item=item, line=line, emit=None, now=now, day=now.date().isoformat(), episodes={}
    )
    assert again is not None, "窗口外的旧句子仍然拦截了新句子"


async def test_a_non_initiative_message_does_not_block(rig) -> None:
    """普通回复里说过的话不拦主动消息：复读事故来自主动层自己。"""

    speaker, conversations, clock = rig
    conversation_id = await conversations.create_conversation(title="对话")
    await conversations.insert_message(
        conversation_id=conversation_id,
        role="assistant",
        content="你回来了。今天挺晚。",
        status="complete",
    )
    item = next(e for e in INITIATIVES if e.id == "boot.night")
    line = "你回来了。今天挺晚。"
    now = clock.now()
    spoken = await speaker._write(
        item=item, line=line, emit=None, now=now, day=now.date().isoformat(), episodes={}
    )
    assert spoken is not None


async def test_a_rewrite_that_lands_on_a_repeat_is_caught(rig) -> None:
    """拦截在 compose 之后：原句不同，改写出来的句子重复，照样拦。"""

    from sora.ports.model import ModelChunk

    speaker, conversations, clock = rig
    item = next(e for e in INITIATIVES if e.id == "boot.first")
    now = clock.now()
    first = await speaker._write(
        item=item,
        line=item.variants[0],
        emit=None,
        now=now,
        day=now.date().isoformat(),
        episodes={},
    )
    assert first is not None

    class _RewriteModel:
        profile_id = "fake-provider"

        async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
            yield ModelChunk(text=item.variants[0], done=True)

    rewriting = InitiativeSpeaker(
        speaker._conversations,
        speaker._relationship,
        speaker._engine,
        clock=clock,
        model=_RewriteModel(),
    )
    rewrite_item = next(e for e in INITIATIVES if e.llm_rewrite)
    second = await rewriting._write(
        item=rewrite_item,
        line=rewrite_item.variants[0],
        emit=None,
        now=now,
        day=now.date().isoformat(),
        episodes={},
    )
    assert second is None, "改写产出的重复句没有拦住"
    state = await _state_row(rewriting)
    assert state["silence_last"]["reason"] == "repeat"
