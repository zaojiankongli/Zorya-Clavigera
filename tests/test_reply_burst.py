"""Human pacing (2026-10-15): one reply may arrive as several short bubbles.

The model writes a bare ``§`` line between messages and a ``§§`` line when she
means to come back to it after a wider beat; the runtime turns each part into
its own assistant row -- the earlier bubble settles while the next one is
still "typing" -- and every later bubble waits a short, configurable pause
before it starts filling in. One turn, one evidence row: memory keeps the
whole reply readable even though the shell shows separate messages.

No separators means one bubble, byte-identical to the single-message path
that existed before the splitter (the guarded default, not a lucky accident).

These tests drive the production entry (``runs.send``) and read the rows and
events the shell would see; the last two are source-level fences on the
labels the shell renders.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore, MessageStatus
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

COMPLETE = MessageStatus.COMPLETE.value
STREAMING = MessageStatus.STREAMING.value

SHELL_COMPANION = (
    Path(__file__).resolve().parents[1] / "shell" / "src" / "composables" / "useCompanion.ts"
)
SHELL_CHAT_PANE = (
    Path(__file__).resolve().parents[1] / "shell" / "src" / "components" / "ChatPane.vue"
)
SHELL_APP = Path(__file__).resolve().parents[1] / "shell" / "src" / "App.vue"


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "burst.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    yield conversations, engine
    await dispose_engine(engine)


@pytest.fixture
def events():
    out: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        out.append((type_, payload))

    return out, emit


async def _settle(runs, run_id: str) -> None:
    """Wait for one turn to end: terminal row AND controller slot release."""
    active = runs._active.get(run_id)
    if active is not None:
        await asyncio.gather(active.task, return_exceptions=True)


async def _assistant_rows(engine) -> list[tuple[str, str, str]]:
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT id, status, content FROM messages "
                "WHERE role = 'assistant' ORDER BY created_at, rowid"
            )
        )
        return [(row[0], row[1], row[2]) for row in result.all()]


async def _evidence(engine) -> list[tuple[str, str]]:
    async with engine.connect() as conn:
        result = await conn.execute(
            text("SELECT kind, content FROM interaction_evidence ORDER BY created_at, rowid")
        )
        return [(row[0], row[1]) for row in result.all()]


class _ScriptedModel:
    """A model whose reply is fixed; the test may slice it into chunks."""

    profile_id = "scripted"

    def __init__(self, text: str = "", *, chunks: list[str] | None = None) -> None:
        self.text = text
        self.chunks = chunks
        self.calls = 0

    async def stream(self, *, system, history, user_text, tools=None):
        self.calls += 1
        pieces = self.chunks if self.chunks is not None else [self.text]
        for piece in pieces:
            yield ModelChunk(text=piece, done=False)
        yield ModelChunk(text="", done=True)


class _StampMixin:
    """Record monotonic times alongside events so pauses can be measured."""

    def __init__(self, out: list[tuple[str, dict]]) -> None:
        self.out = out
        self.stamps: dict[str, float] = {}

    async def emit(self, type_: str, payload: dict) -> None:
        now = time.monotonic()
        self.out.append((type_, payload))
        if (
            type_ == "conversation.message"
            and payload.get("role") == "assistant"
            and payload.get("status") == STREAMING
            and payload.get("content") == ""
        ):
            self.stamps.setdefault("announce", now)
        elif type_ == "conversation.delta" and "announce" in self.stamps:
            self.stamps.setdefault("first_delta", now)


async def test_a_marker_written_inline_never_reaches_the_reader(rig, events) -> None:
    """**标记不是内容** ✓——**读者不该看见一个「§」** ✓。

    这一条是从**真的那一次 provider 跑**里长出来的 ✓：她答的是「恭喜啊，升职了！§」 ✓
    **接一行再说话** ✓——**标记在行尾** ✓（**不是独占一行** ✓），**分不开** ✓，
    于是**那个「§」就跟着进了消息** ✓。**产品不能把这个漏给人看** ✓。
    """

    conversations, engine = rig
    out, emit = events
    model = _ScriptedModel(
        "恭喜啊，升职了！§\n通勤确实磨人，不过晚上吃火锅庆祝很应景。"
    )
    runs = RunController(conversations, model, emit=emit, burst_pause_s=0.0)

    started = await runs.send(conversation_id=None, text="我升职了")
    await _settle(runs, started["run_id"])

    rows = await _assistant_rows(engine)
    shown = [content for _, _, content in rows]
    assert all("§" not in content for content in shown), shown
    # The text is untouched otherwise: only the marker goes.
    assert any("恭喜啊，升职了！" in content for content in shown)


async def test_a_marker_at_the_start_of_a_line_opens_the_next_bubble(rig, events) -> None:
    """真的那一次 provider 跑写下的是「…\\n\\n§ 先别急着说事」：标记在行首，
    后面直接跟正文。2026-11-21 的 259 条回复里有 7 条这样把「§」漏给了读者。"""

    conversations, engine = rig
    out, emit = events
    model = _ScriptedModel("累成这样。\n\n§ 先别急着说事，坐会儿。")
    runs = RunController(conversations, model, emit=emit, burst_pause_s=0.0)

    started = await runs.send(conversation_id=None, text="今天好累啊")
    await _settle(runs, started["run_id"])

    rows = await _assistant_rows(engine)
    assert [(status, content) for _, status, content in rows] == [
        (COMPLETE, "累成这样。"),
        (COMPLETE, "先别急着说事，坐会儿。"),
    ]
    assert all("§" not in content for _, _, content in rows)


async def test_a_marker_at_the_very_start_is_dropped(rig, events) -> None:
    """回复以标记开头时没有断点可切，标记仍然不是内容。"""

    conversations, engine = rig
    out, emit = events
    model = _ScriptedModel("§ 在的。")
    runs = RunController(conversations, model, emit=emit, burst_pause_s=0.0)

    started = await runs.send(conversation_id=None, text="在吗")
    await _settle(runs, started["run_id"])

    rows = await _assistant_rows(engine)
    assert [(status, content) for _, status, content in rows] == [(COMPLETE, "在的。")]


async def test_a_separator_splits_the_reply_into_bubbles(rig, events) -> None:
    conversations, engine = rig
    out, emit = events
    model = _ScriptedModel("在的。\n§\n刚忙完手头那点事。")
    runs = RunController(conversations, model, emit=emit, burst_pause_s=0.0)

    started = await runs.send(conversation_id=None, text="在吗")
    await _settle(runs, started["run_id"])

    rows = await _assistant_rows(engine)
    assert [(status, content) for _, status, content in rows] == [
        (COMPLETE, "在的。"),
        (COMPLETE, "刚忙完手头那点事。"),
    ]
    # The anchor the ack named is the first bubble, as the shell expects.
    assert started["assistant_message_id"] == rows[0][0]

    # One turn, one evidence row: memory keeps the reply as a whole.
    assert await _evidence(engine) == [
        ("user_turn", "在吗"),
        ("assistant_turn", "在的。\n刚忙完手头那点事。"),
    ]

    # The next turn reads the reply as two messages, in the order shown.
    history = await conversations.history(started["conversation_id"], for_model=False)
    shown = [m.content for m in history if m.role == "assistant"]
    assert shown == ["在的。", "刚忙完手头那点事。"]

    deltas = [p for t, p in out if t == "conversation.delta"]
    assert {p["message_id"] for p in deltas} == {rows[0][0], rows[1][0]}
    assert deltas[-1]["message_id"] == rows[1][0]
    assert deltas[-1]["done"] is True
    # Text for bubble 1 went out under its own id, before bubble 2 was born.
    assert deltas[0]["text"] == "在的。"
    assert deltas[0]["message_id"] == rows[0][0]

    # Bubble 2 was announced as a typing bubble (empty, streaming) first.
    announces = [
        p
        for t, p in out
        if t == "conversation.message"
        and p.get("role") == "assistant"
        and p.get("status") == STREAMING
        and p.get("content") == ""
    ]
    assert [p["id"] for p in announces] == [rows[1][0]]

    # Bubble 1 settled while bubble 2 was still open.
    settles = [
        p
        for t, p in out
        if t == "conversation.message"
        and p.get("id") == rows[0][0]
        and p.get("status") == COMPLETE
    ]
    assert settles and settles[0]["content"] == "在的。"


async def test_the_next_bubble_waits_her_beat(rig) -> None:
    conversations, engine = rig
    out: list[tuple[str, dict]] = []
    stamp = _StampMixin(out)
    model = _ScriptedModel("先这样。\n§\n再补充一句。")
    runs = RunController(
        conversations, model, emit=stamp.emit, burst_pause_s=0.25
    )

    started = await runs.send(conversation_id=None, text="在吗")
    await _settle(runs, started["run_id"])

    assert len(await _assistant_rows(engine)) == 2
    assert "announce" in stamp.stamps and "first_delta" in stamp.stamps
    gap = stamp.stamps["first_delta"] - stamp.stamps["announce"]
    assert gap >= 0.2, f"the typing pause was skipped (gap={gap:.3f}s)"


async def test_a_separator_split_across_chunks_still_splits(rig, events) -> None:
    """The marker is withheld at a chunk boundary instead of leaking text."""
    conversations, engine = rig
    out, emit = events
    model = _ScriptedModel(chunks=["在的。\n", "§", "\n刚忙完手头那点事。"])
    runs = RunController(conversations, model, emit=emit, burst_pause_s=0.0)

    started = await runs.send(conversation_id=None, text="在吗")
    await _settle(runs, started["run_id"])

    rows = await _assistant_rows(engine)
    assert [(status, content) for _, status, content in rows] == [
        (COMPLETE, "在的。"),
        (COMPLETE, "刚忙完手头那点事。"),
    ]
    # No stray "§" ever reached a bubble.
    assert all("§" not in content for _, _, content in rows)


async def test_the_long_marker_takes_a_wider_pause(rig) -> None:
    conversations, engine = rig
    out: list[tuple[str, dict]] = []
    stamp = _StampMixin(out)
    model = _ScriptedModel("在的。\n§§\n刚才说的那句我再想想。")
    runs = RunController(
        conversations,
        model,
        emit=stamp.emit,
        burst_pause_s=0.05,
        burst_long_pause_s=0.6,
    )

    started = await runs.send(conversation_id=None, text="在吗")
    await _settle(runs, started["run_id"])

    assert len(await _assistant_rows(engine)) == 2
    gap = stamp.stamps["first_delta"] - stamp.stamps["announce"]
    # The long form was used, not the short beat.
    assert gap >= 0.5, f"the wide pause was skipped (gap={gap:.3f}s)"


async def test_a_reply_without_separators_is_one_message(rig, events) -> None:
    conversations, engine = rig
    out, emit = events
    model = _ScriptedModel("就是这样，没什么事。")
    runs = RunController(conversations, model, emit=emit, burst_pause_s=0.25)

    started = await runs.send(conversation_id=None, text="在吗")
    await _settle(runs, started["run_id"])

    rows = await _assistant_rows(engine)
    assert len(rows) == 1
    assert rows[0] == (
        started["assistant_message_id"],
        COMPLETE,
        "就是这样，没什么事。",
    )
    assert await _evidence(engine) == [
        ("user_turn", "在吗"),
        ("assistant_turn", "就是这样，没什么事。"),
    ]
    deltas = [p for t, p in out if t == "conversation.delta"]
    assert all(p["message_id"] == started["assistant_message_id"] for p in deltas)
    # The single-bubble path emits no typing announce of its own.
    assert not any(
        t == "conversation.message"
        and p.get("role") == "assistant"
        and p.get("status") == STREAMING
        for t, p in out
    )


async def test_a_trailing_separator_does_not_leave_an_empty_bubble(rig, events) -> None:
    conversations, engine = rig
    out, emit = events
    model = _ScriptedModel("在的。\n§\n")
    runs = RunController(conversations, model, emit=emit, burst_pause_s=0.0)

    started = await runs.send(conversation_id=None, text="在吗")
    await _settle(runs, started["run_id"])

    rows = await _assistant_rows(engine)
    assert [(status, content) for _, status, content in rows] == [(COMPLETE, "在的。")]
    # Evidence is the reply, not the markup: the split's trailing blank line
    # is trimmed.
    assert await _evidence(engine) == [
        ("user_turn", "在吗"),
        ("assistant_turn", "在的。"),
    ]


def test_the_shell_shows_no_loading_bubble_while_a_reply_is_still_being_typed() -> None:
    """QQ-style (2026-10-19, the user's own request): no placeholder bubble.

    The old pane put an empty bubble with 「正在输入…」 in the conversation while a
    reply was still arriving. The user asked for QQ's behaviour instead: the bubble
    appears when the reply is finished, and the only hint while waiting is a small
    line next to the input box. The store keeps the streaming row (that is where
    the text accumulates); the PANE is what hides it.
    """
    pane = SHELL_CHAT_PANE.read_text(encoding="utf-8")
    assert "visibleMessages" in pane, "the pane must filter the streaming row out"
    assert 'role === "assistant" && m.status === "streaming"' in pane
    # The waiting hint is the grey line under the conversation name (App.vue), not a
    # bubble and not a composer-row label.
    app = SHELL_APP.read_text(encoding="utf-8")
    assert "早空正在输入…" in app
    assert 'data-testid="conversation-typing"' in app
    assert "typing-hint" not in pane
    # The old in-conversation wording must be gone: those two strings were only
    # ever shown on a placeholder bubble.
    assert "正在输入…" not in pane
    assert "正在回应" not in pane


def test_the_shell_plays_bubbles_of_one_run_in_order() -> None:
    source = SHELL_COMPANION.read_text(encoding="utf-8")
    # Consecutive bubbles of the same run must not clear each other's voice:
    # the queue is reset only when the run id changes.
    assert "lastSpokenRunId" in source
    assert "speakUtteranceQueue(text, done.id, append)" in source
