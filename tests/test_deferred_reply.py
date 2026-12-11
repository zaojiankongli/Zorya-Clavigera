"""Deferred reply (2026-10-15): the user's message waits while she is busy.

Two halves, one promise -- nothing the user sends disappears. While the busy
override is set the message is parked as a ``messages`` row with status
``deferred`` (the queue is the status column itself); once she is free --
``life.override_clear``, the 30 s pump in app.py, a restart, or the next
message -- the parked rows go to the model in ONE turn that carries their
arrival times, and each row flips to ``complete`` against that run.

These tests go through the production entries (``runs.send``,
``runs.flush_deferred``, ``store.recover_incomplete_after_restart``) rather than
private helpers, so the contract they pin is the one the handlers and the
pump actually call.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore, MessageStatus
from sora.ipc.handlers.conversation import conversation_send
from sora.ports.model import ModelChunk, OfflineModel
from sora.presence.companion_life import CompanionLifeStore
from sora.presence.reply_pacing import ReplyPacing
from sora.protocol import CommandType, Envelope
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

DEFERRED = MessageStatus.DEFERRED.value
COMPLETE = MessageStatus.COMPLETE.value

SHELL_COMPANION = (
    Path(__file__).resolve().parents[1] / "shell" / "src" / "composables" / "useCompanion.ts"
)
SHELL_CHAT_PANE = (
    Path(__file__).resolve().parents[1] / "shell" / "src" / "components" / "ChatPane.vue"
)


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    life = CompanionLifeStore(engine)
    await life.ensure_schema()
    # These tests are about the busy override, not the schedule: pin a window
    # that covers the whole clock so a run at 03:00 local does not turn every
    # "she is free" assertion into an overnight hold (that path has its own
    # file, tests/test_reply_hold.py).
    await life.set_workday(start="00:00", end="23:59")
    yield conversations, life, engine
    await dispose_engine(engine)


@pytest.fixture
def events():
    out: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        out.append((type_, payload))

    return out, emit


async def _settle(runs, run_id: str) -> None:
    """Wait for one turn to end: terminal row AND controller slot release.

    ``send`` registers the task before it returns, so awaiting it waits for
    the finalizer too. Polling the ``runs`` row alone would leave a window
    where the row is terminal but ``active_run_for`` still reports the turn
    in flight -- the flush trigger would be skipped and the test would flake.
    """
    active = runs._active.get(run_id)
    if active is not None:
        await asyncio.gather(active.task, return_exceptions=True)


async def _rows(engine) -> list[tuple[str, str, str | None]]:
    # ``rowid``, not ``id``: see test_reply_burst._assistant_rows -- ties on
    # the microsecond created_at must fall back to insertion order, not to a
    # random UUID4.
    async with engine.connect() as conn:
        result = await conn.execute(
            text("SELECT role, status, run_id FROM messages ORDER BY created_at, rowid")
        )
        return [(row[0], row[1], row[2]) for row in result.all()]


class _SilentBlocker:
    """A turn that stays in flight and has produced nothing yet."""

    profile_id = "slow"

    def __init__(self) -> None:
        self.release = asyncio.Event()

    async def stream(self, *, system, history, user_text, tools=None):
        await self.release.wait()
        yield ModelChunk(text="答完了", done=False)
        yield ModelChunk(text="", done=True)


async def test_a_superseded_message_is_not_dropped(rig, events) -> None:
    """连发两条：第一条被取消后要回到队列，由下一个回合一起答。

    没有这一步，对方看到的是「发了三条，只回了最后一条」，中间那条静默消失。
    """

    conversations, life, engine = rig
    _, emit = events
    model = _SilentBlocker()
    runs = RunController(
        conversations,
        model,
        emit=emit,
        companion_life=life,
        pacing=ReplyPacing.off(),
    )

    first = await runs.send(conversation_id=None, text="今天好累啊")
    cid = str(first["conversation_id"])
    second = await runs.send(conversation_id=cid, text="晚上吃什么好呢")

    model.release.set()
    await _settle(runs, str(second["run_id"]))

    # 第一条被取消回合丢下的消息，由第二个回合一起答：两条都挂在同一个 run 上。
    rows = await _rows(engine)
    answered = [row for row in rows if row[0] == "user" and row[1] == COMPLETE]
    assert len(answered) == 2
    assert {row[2] for row in answered} == {str(second["run_id"])}


async def _evidence(engine) -> list[str]:
    """The ``user_turn`` evidence rows: what the model was asked, in order.

    The assistant side writes its own ``assistant_turn`` row; the assertions
    in this file are about the composed user turn, so only those count.
    """
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT content FROM interaction_evidence "
                "WHERE kind = 'user_turn' ORDER BY created_at, rowid"
            )
        )
        return [row[0] for row in result.all()]


async def _assistant_text(engine) -> str:
    async with engine.connect() as conn:
        return (
            await conn.execute(
                text(
                    "SELECT content FROM messages WHERE role = 'assistant' "
                    # rowid DESC == "the newest row", exactly; created_at is
                    # microsecond resolution and id is a random UUID4.
                    "ORDER BY created_at DESC, rowid DESC LIMIT 1"
                )
            )
        ).scalar_one_or_none() or ""


class _BlockingModel:
    """A turn that stays in flight until the test releases it."""

    profile_id = "slow"

    def __init__(self) -> None:
        self.release = asyncio.Event()

    async def stream(self, *, system, history, user_text, tools=None):
        yield ModelChunk(text="稍等", done=False)
        await self.release.wait()
        yield ModelChunk(text="……好了", done=False)
        yield ModelChunk(text="", done=True)


async def test_busy_parks_the_message_without_a_run(rig, events) -> None:
    conversations, life, engine = rig
    out, emit = events
    runs = RunController(conversations, OfflineModel(), emit=emit, companion_life=life)
    await life.set_override(kind="busy", note="见客户")

    result = await runs.send(conversation_id=None, text="在吗")

    assert result["deferred"] is True
    assert result["reason"] == "busy"
    # No promised end time: the ack says null instead of inventing one.
    assert "until" in result and result["until"] is None
    assert "run_id" not in result
    assert await _rows(engine) == [("user", DEFERRED, None)]
    # nothing was dispatched: no run, no evidence, no model call
    async with engine.connect() as conn:
        assert (
            await conn.execute(text("SELECT COUNT(*) FROM runs"))
        ).scalar_one() == 0
        assert (
            await conn.execute(text("SELECT COUNT(*) FROM interaction_evidence"))
        ).scalar_one() == 0
    assert not any(t == "conversation.run_state" for t, _ in out)
    parked = [
        p for t, p in out if t == "conversation.message" and p.get("status") == DEFERRED
    ]
    assert len(parked) == 1
    assert parked[0]["content"] == "在吗"


async def test_same_microsecond_parked_rows_keep_arrival_order(rig) -> None:
    """The delivery queue is deterministic even when ``created_at`` ties.

    ``created_at`` is microsecond resolution, so two messages sent within the
    same microsecond share the sort key. The tie-break must then be arrival
    order (``rowid``), never the random UUID4 in ``id`` -- read the other way,
    the user watches her own two messages being handed over backwards.

    No wall clock is involved: both rows are pinned to one identical
    timestamp, and their ids are chosen so that ordering by ``id`` would
    invert them. The negative control below states that inversion outright,
    so this test can only pass because the secondary key is ``rowid``.
    """
    conversations, _life, engine = rig
    cid = await conversations.create_conversation()
    first = await conversations.insert_message(
        conversation_id=cid,
        role="user",
        content="第一条",
        status=DEFERRED,
        message_id="ffffffff-ffff-4fff-8fff-ffffffffffff",
    )
    second = await conversations.insert_message(
        conversation_id=cid,
        role="user",
        content="第二条",
        status=DEFERRED,
        message_id="00000000-0000-4000-8000-000000000000",
    )
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE messages SET created_at = :ts WHERE id IN (:a, :b)"),
            {"ts": "2026-10-15T10:00:00.000123+00:00", "a": first, "b": second},
        )

    parked = await conversations.deferred_messages(cid)

    # Negative control: the two ids really do sort opposite to arrival, so
    # ``ORDER BY created_at, id`` would return 第二条 first (deterministically
    # wrong here, at random in production).
    assert second < first
    assert [row["content"] for row in parked] == ["第一条", "第二条"]
    assert [row["id"] for row in parked] == [first, second]


class _Ctx:
    """The handler's context: only what conversation_send reads."""

    _realtime = None
    onboarding = None

    def __init__(self, runs, conversations) -> None:
        self.runs = runs
        self.conversations = conversations


async def test_send_handler_ack_carries_the_park_unchanged(rig, events) -> None:
    """The IPC entry the shell actually calls: the ack keeps every deferred key."""
    conversations, life, engine = rig
    out, emit = events
    runs = RunController(conversations, OfflineModel(), emit=emit, companion_life=life)
    ctx = _Ctx(runs, conversations)
    until = datetime.now(UTC) + timedelta(hours=2)
    await life.set_override(kind="busy", note="开会", until=until)

    reply = await conversation_send(
        ctx, Envelope(type=CommandType.CONVERSATION_SEND, payload={"text": "在吗"})
    )

    assert reply.type == "conversation.ack"
    assert reply.payload["deferred"] is True
    assert reply.payload["reason"] == "busy"
    assert reply.payload["until"] == until.isoformat()
    assert "run_id" not in reply.payload
    parked_id = reply.payload["user_message_id"]
    assert await _rows(engine) == [("user", DEFERRED, None)]
    async with engine.connect() as conn:
        status = (
            await conn.execute(
                text("SELECT status FROM messages WHERE id = :id"), {"id": parked_id}
            )
        ).scalar_one_or_none()
    assert status == DEFERRED


async def test_free_send_merges_the_backlog_into_one_turn(rig, events) -> None:
    conversations, life, engine = rig
    out, emit = events
    runs = RunController(conversations, OfflineModel(), emit=emit, companion_life=life)
    await life.set_override(kind="busy")
    first = await runs.send(conversation_id=None, text="第一条")
    cid = first["conversation_id"]
    await runs.send(conversation_id=cid, text="第二条")
    assert await _rows(engine) == [("user", DEFERRED, None), ("user", DEFERRED, None)]

    await life.clear_override()
    started = await runs.send(conversation_id=cid, text="我回来了")
    await _settle(runs, started["run_id"])

    rows = await _rows(engine)
    assert rows[0] == ("user", COMPLETE, started["run_id"])
    assert rows[1] == ("user", COMPLETE, started["run_id"])
    assert rows[2] == ("user", COMPLETE, started["run_id"])
    assert rows[3][0] == "assistant" and rows[3][1] == COMPLETE
    # The evidence row is this turn's real words, in arrival order -- never
    # the 「几条消息」 frame that used to be composed for the prompt.
    evidence = await _evidence(engine)
    assert len(evidence) == 1
    assert "第一条" in evidence[0] and "第二条" in evidence[0] and "我回来了" in evidence[0]
    assert "下面几条是刚才发来的消息" not in evidence[0]
    assert "[" not in evidence[0].split("第一条")[0]


class _RecordingModel:
    """Records what the model was asked: history + user_text per round."""

    profile_id = "recording"

    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def stream(self, *, system, history, user_text, tools=None):
        self.calls.append({"history": list(history), "user_text": user_text})
        yield ModelChunk(text="收到", done=False)
        yield ModelChunk(text="", done=True)


async def test_every_delivered_row_reaches_the_model_exactly_once(rig, events) -> None:
    """The parked rows read as the messages they are: all but the newest in
    history, the newest as the turn text. Each appears once, in arrival order."""
    conversations, life, engine = rig
    out, emit = events
    model = _RecordingModel()
    runs = RunController(conversations, model, emit=emit, companion_life=life)
    await life.set_override(kind="busy")
    first = await runs.send(conversation_id=None, text="甲条")
    await runs.send(conversation_id=first["conversation_id"], text="乙条")
    await life.clear_override()

    delivered = await runs.flush_deferred()
    await _settle(runs, delivered[0]["run_id"])

    assert len(model.calls) == 1
    call = model.calls[0]
    assert call["user_text"] == "乙条"
    assert [m["content"] for m in call["history"]] == ["甲条"]
    # No 「几条消息」 frame in front of her: the frame used to be what memory
    # and retrieval received as well.
    assert all(
        "下面几条是刚才发来的消息" not in spoken
        for spoken in [call["user_text"], *[m["content"] for m in call["history"]]]
    )


async def test_flush_delivers_after_clear_and_flips_rows(rig, events) -> None:
    conversations, life, engine = rig
    out, emit = events
    runs = RunController(conversations, OfflineModel(), emit=emit, companion_life=life)
    await life.set_override(kind="busy")
    first = await runs.send(conversation_id=None, text="晚点再说")
    await life.clear_override()

    delivered = await runs.flush_deferred()

    assert len(delivered) == 1
    run_id = delivered[0]["run_id"]
    await _settle(runs, run_id)
    rows = await _rows(engine)
    assert rows[0] == ("user", COMPLETE, run_id)
    assert rows[1][0] == "assistant" and rows[1][1] == COMPLETE
    # Evidence carries the composed turn text, not the bare last message.
    evidence = await _evidence(engine)
    assert len(evidence) == 1 and "晚点再说" in evidence[0]
    # the shell learns the flip from a re-emitted conversation.message
    flips = [
        p
        for t, p in out
        if t == "conversation.message"
        and p.get("id") == first["user_message_id"]
        and p.get("status") == COMPLETE
    ]
    assert flips and flips[0]["run_id"] == run_id


async def test_flush_waits_while_still_busy(rig, events) -> None:
    conversations, life, engine = rig
    out, emit = events
    runs = RunController(conversations, OfflineModel(), emit=emit, companion_life=life)
    await life.set_override(kind="busy")
    await runs.send(conversation_id=None, text="在忙也发")

    assert await runs.flush_deferred() == []
    assert await _rows(engine) == [("user", DEFERRED, None)]


class _RestingClock:
    """23:00 local: outside her 09:00-18:00 workday, so `reply_hold` says resting."""

    def now(self):
        return datetime.now().astimezone().replace(hour=23, minute=0, second=0, microsecond=0)


async def test_flush_stays_parked_while_she_is_resting(rig, events) -> None:
    """`flush_deferred` reads the WALL clock, and outside her workday it delivers nothing.

    This is the rule that made a gateway test of mine green at 19:00 and red at 23:26
    (P-334): the flush asks `reply_hold` about the CURRENT phase, and outside
    09:00-18:00 the answer is "resting", so the park stays parked. The neighbouring
    test covers the busy override; this covers the schedule half, which had no test of
    the flush path at all (`test_reply_hold.py` tests the pure phase function, not its
    use here).

    Pinned with a fixed clock so neither side of the rule depends on when the suite runs.
    """

    conversations, life, engine = rig
    out, emit = events
    # The rig pins a 24-hour workday (00:00-23:59) so no test ever rests by
    # accident -- that is exactly why the rest of this file is clock-independent.
    # This test wants the opposite, so it puts a real window back.
    await life.set_workday(start="09:00", end="18:00")
    runs = RunController(
        conversations,
        OfflineModel(),
        emit=emit,
        companion_life=life,
        clock=_RestingClock(),
    )
    await life.set_override(kind="busy")
    await runs.send(conversation_id=None, text="晚上说的这句")
    await life.clear_override()

    assert await runs.flush_deferred() == []
    assert await _rows(engine) == [("user", DEFERRED, None)]


async def test_flush_skips_a_conversation_with_a_turn_in_flight(rig, events) -> None:
    conversations, life, engine = rig
    out, emit = events
    model = _BlockingModel()
    runs = RunController(conversations, model, emit=emit, companion_life=life)
    started = await runs.send(conversation_id=None, text="先回这个")
    cid = started["conversation_id"]
    await life.set_override(kind="busy")
    await runs.send(conversation_id=cid, text="忙完看")
    await life.clear_override()

    assert await runs.flush_deferred() == []

    model.release.set()
    await _settle(runs, started["run_id"])
    delivered = await runs.flush_deferred()
    assert len(delivered) == 1
    await _settle(runs, delivered[0]["run_id"])


async def test_parked_rows_survive_restart_and_deliver_on_the_next_controller(
    rig, events
) -> None:
    conversations, life, engine = rig
    out, emit = events
    runs = RunController(conversations, OfflineModel(), emit=emit, companion_life=life)
    await life.set_override(kind="busy")
    await runs.send(conversation_id=None, text="还在吗")
    await life.clear_override()

    # what startup runs must not touch: deferred rows are not "streaming"
    await conversations.recover_incomplete_after_restart()
    assert await _rows(engine) == [("user", DEFERRED, None)]

    fresh = RunController(conversations, OfflineModel(), emit=emit, companion_life=life)
    delivered = await fresh.flush_deferred()
    assert len(delivered) == 1
    await _settle(fresh, delivered[0]["run_id"])
    assert (await _rows(engine))[0][1] == COMPLETE


class _ToneSynth:
    """最小合成器端口：只记下被要求合成的句子，回一段假 PCM。"""

    profile_id = "tone-tts"
    audio_encoding = "pcm_s16le"
    audio_sample_rate = 24000

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def synthesize(self, *, text: str) -> bytes:
        self.calls.append(text)
        return b"\x01\x02" * 8


async def _park(rig, events, *, speak: bool):
    conversations, life, engine = rig
    out, emit = events
    synth = _ToneSynth()
    runs = RunController(
        conversations,
        OfflineModel(),
        emit=emit,
        companion_life=life,
        synthesizer=synth,
    )
    await life.set_override(kind="busy")
    parked = await runs.send(conversation_id=None, text="看图了吗", speak=speak)
    await life.clear_override()
    return runs, synth, parked, out


async def test_a_parked_text_surface_stays_silent_after_delivery(rig, events) -> None:
    """迟到投递的版面跟它进来时一样：文字通道的回合不合成语音。

    负对照是 test_a_parked_desktop_surface_speaks_after_delivery -- 同一条流程、
    只差 speak=True，那时 voice.audio 与合成调用都真的出现。
    """

    conversations, life, engine = rig
    runs, synth, parked, out = await _park(rig, events, speak=False)

    delivered = await runs.flush_deferred()
    assert len(delivered) == 1
    await _settle(runs, delivered[0]["run_id"])

    assert [p for t, p in out if t == "voice.audio"] == []
    assert synth.calls == []
    async with engine.connect() as conn:
        produced_by = (
            await conn.execute(
                text("SELECT produced_by FROM messages WHERE id = :id"),
                {"id": parked["user_message_id"]},
            )
        ).scalar_one()
    assert produced_by == "text-surface"


async def test_a_parked_desktop_surface_speaks_after_delivery(rig, events) -> None:
    """负对照：默认版面（桌面壳）上的停放消息，投递时照常出声。"""

    conversations, life, engine = rig
    runs, synth, parked, out = await _park(rig, events, speak=True)

    delivered = await runs.flush_deferred()
    assert len(delivered) == 1
    await _settle(runs, delivered[0]["run_id"])

    assert [p for t, p in out if t == "voice.audio"]
    assert synth.calls


async def test_expired_override_becomes_deliverable(rig, events) -> None:
    conversations, life, engine = rig
    out, emit = events
    runs = RunController(conversations, OfflineModel(), emit=emit, companion_life=life)
    await life.set_override(kind="busy", until=datetime.now(UTC) + timedelta(hours=1))
    await runs.send(conversation_id=None, text="到期就该放行")
    assert await runs.flush_deferred() == []

    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE companion_life_state SET override_until = :u WHERE id = 1"),
            {"u": (datetime.now(UTC) - timedelta(minutes=1)).isoformat()},
        )

    delivered = await runs.flush_deferred()
    assert len(delivered) == 1
    await _settle(runs, delivered[0]["run_id"])
    assert (await _rows(engine))[0][1] == COMPLETE


async def test_flush_delivers_each_conversation_once(rig, events) -> None:
    conversations, life, engine = rig
    out, emit = events
    runs = RunController(conversations, OfflineModel(), emit=emit, companion_life=life)
    await life.set_override(kind="busy")
    await runs.send(conversation_id=None, text="甲")
    await runs.send(conversation_id=None, text="乙")
    await life.clear_override()

    delivered = await runs.flush_deferred()

    assert len(delivered) == 2
    for item in delivered:
        await _settle(runs, item["run_id"])
    rows = await _rows(engine)
    assert [r[1] for r in rows if r[0] == "user"] == [COMPLETE, COMPLETE]


async def test_without_the_override_nothing_changes(rig, events) -> None:
    conversations, life, engine = rig
    out, emit = events
    runs = RunController(conversations, OfflineModel(), emit=emit, companion_life=life)

    started = await runs.send(conversation_id=None, text="你好")

    assert "deferred" not in started
    await _settle(runs, started["run_id"])
    rows = await _rows(engine)
    assert rows[0] == ("user", COMPLETE, started["run_id"])
    assert rows[1][0] == "assistant" and rows[1][1] == COMPLETE


async def test_shell_keeps_the_stop_button_and_says_nothing_about_the_park() -> None:
    """The shell half, source-level (there is no shell test runner).

    A deferred ack carries no run_id, and the ack branch used to blank
    ``activeRunId`` unconditionally -- which would hide the stop button of a
    turn that a parked message deliberately does NOT cancel.

    The parked row itself is not labelled either: in a normal chat, waiting
    is not an event. Her message simply arrives later.
    """
    companion = SHELL_COMPANION.read_text(encoding="utf-8")
    assert "if (runId) activeRunId.value = runId;" in companion
    chat_pane = SHELL_CHAT_PANE.read_text(encoding="utf-8")
    assert "已收好" not in chat_pane
    # The status line belongs to her side only. The rows now come from the
    # date/time wrapper, so the message is reached as row.message (2026-07-20).
    assert (
        "row.message.role === 'assistant' && row.message.status !== 'complete'"
        in chat_pane
    )

async def test_a_bookkeeping_failure_does_not_fail_the_delivered_turn(
    rig, events, caplog
) -> None:
    """网关簿记失败只记一条警告：回合已经投出去了，不能反过来把它报成失败。"""

    import logging

    conversations, life, engine = rig
    out, emit = events
    runs = RunController(conversations, OfflineModel(), emit=emit, companion_life=life)

    class _BrokenGateway:
        async def deliver_by_user_message(self, *args, **kwargs):  # noqa: ANN002, ANN003
            raise RuntimeError("gateway storage down")

    runs.attach_gateway_store(_BrokenGateway())
    await life.set_override(kind="busy")
    await runs.send(conversation_id=None, text="晚点再说")
    await life.clear_override()

    with caplog.at_level(logging.WARNING):
        delivered = await runs.flush_deferred()
    assert len(delivered) == 1, "簿记失败不该让这次投递消失"
    await _settle(runs, delivered[0]["run_id"])
    assert "bookkeeping failed" in caplog.text
