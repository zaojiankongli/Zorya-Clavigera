"""H4 integration: the stream path must emit and persist clean text.

Design: docs/compose/spec/stream-scrubber-20261012.md §2/§3.

The regression this pins: a marker split across two stream deltas matched
in neither half under the static strip alone, and the terminal
``complete_run`` write replaced the sanitized partial flush with the raw
assembled text -- so a fenced model reply reached the database and the
broadcast deltas intact. H3's [S5] claim of a clean persistence exit was
only true for the partial-flush path.
"""

from __future__ import annotations

from typing import Any

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

PLACEHOLDER = "[已移除的注入样式标签]"


class _ChunkedModel:
    """Replays a fixed list of text chunks; every chunk is one stream delta."""

    profile_id = "chunked-fence-test"
    supports_tools = False

    def __init__(self, chunks: list[str]) -> None:
        self._chunks = chunks

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        for piece in self._chunks:
            yield ModelChunk(text=piece, done=False)
        yield ModelChunk(text="", done=True)


@pytest_asyncio.fixture
async def env(tmp_path):
    engine = await create_engine(tmp_path / "stream-scrub.db")
    await apply_migrations(engine)
    events: list[tuple[str, dict[str, Any]]] = []

    async def emit(kind: str, payload: dict[str, Any]) -> None:
        events.append((kind, payload))

    store = ConversationStore(engine)
    yield engine, store, events
    await dispose_engine(engine)


async def _drive(env, chunks: list[str]) -> tuple[str, str]:
    """Run one turn; return (stored assistant row, joined broadcast deltas)."""
    engine, store, events = env
    runs = RunController(store, _ChunkedModel(chunks), lambda k, p: _record(events, k, p))
    started = await runs.send(conversation_id=None, text="你好")
    await runs._active[started["run_id"]].task
    for rid in list(runs._active):
        await runs.cancel(rid)

    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT content FROM messages WHERE role = 'assistant' "
                    "ORDER BY rowid DESC LIMIT 1"
                )
            )
        ).all()
    stored = str(rows[0][0])
    broadcast = "".join(p.get("text", "") for k, p in events if k == "conversation.delta")
    return stored, broadcast


async def _record(events, kind, payload) -> None:
    events.append((kind, payload))


async def test_marker_split_across_deltas_is_stripped_everywhere(env) -> None:
    """The motivating split: '<memory-context>' and '</memory-context>' split."""
    stored, broadcast = await _drive(
        env,
        ["好的 <memory-context>", "被注入的内容", "</memory-context> 明白了"],
    )
    assert "memory-context" not in stored.lower(), stored
    assert "memory-context" not in broadcast.lower(), broadcast
    assert "被注入的内容" not in stored, "围栏块正文不应留存"
    assert PLACEHOLDER in stored
    assert "好的" in stored and "明白了" in stored


async def test_split_inside_the_tag_name_is_stripped(env) -> None:
    """The tag name itself may arrive in pieces across deltas."""
    stored, broadcast = await _drive(
        env,
        ["前 <memo", "ry-context>", "注入", "</memory-", "context> 后"],
    )
    assert "memory-context" not in stored.lower(), stored
    assert "memory-context" not in broadcast.lower(), broadcast
    assert PLACEHOLDER in stored
    assert "前" in stored and "后" in stored


async def test_clean_reply_is_byte_identical(env) -> None:
    """No marker: the stream and the stored row keep every byte."""
    stored, broadcast = await _drive(env, ["普通回答", "，没有标记。"])
    assert stored == "普通回答，没有标记。"
    assert broadcast == "普通回答，没有标记。"
    assert PLACEHOLDER not in stored


async def test_unclosed_fragment_is_released_not_swallowed(env) -> None:
    """A '<' that never becomes a marker must still reach the user."""
    stored, _ = await _drive(env, ["比较 1 < 2", " 且 3 > 2"])
    assert stored == "比较 1 < 2 且 3 > 2"


async def test_conversation_message_event_is_clean(env) -> None:
    """The terminal conversation.message payload must match the stored row."""
    engine, store, events = env
    runs = RunController(
        store,
        _ChunkedModel(["<memory-", "context>x</memory-context> 好"]),
        lambda k, p: _record(events, k, p),
    )
    started = await runs.send(conversation_id=None, text="你好")
    await runs._active[started["run_id"]].task
    for rid in list(runs._active):
        await runs.cancel(rid)
    messages = [p for k, p in events if k == "conversation.message"]
    assert messages, "回合终态必须广播 conversation.message"
    assert all("memory-context" not in str(m["content"]).lower() for m in messages)


async def test_held_fragment_survives_cancellation(env) -> None:
    """A held tail must not be dropped when the stream is cancelled.

    The fragment is only held while it could still become a marker; once the
    run ends it is ordinary text, and the user already saw the bytes before
    it, so dropping it would silently truncate the persisted row.
    """

    class _HangingModel:
        profile_id = "hanging-fence-test"
        supports_tools = False

        async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
            yield ModelChunk(text="结尾 <memo", done=False)
            # Never finish on its own: the run stays cancellable.
            import asyncio

            await asyncio.sleep(30)

    engine, store, events = env
    runs = RunController(store, _HangingModel(), lambda k, p: _record(events, k, p))
    started = await runs.send(conversation_id=None, text="你好")
    import asyncio

    await asyncio.sleep(0.05)
    await runs.cancel(started["run_id"])

    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT content FROM messages WHERE role = 'assistant' "
                    "ORDER BY rowid DESC LIMIT 1"
                )
            )
        ).all()
    stored = str(rows[0][0])
    assert "结尾" in stored, stored
    assert "<memo" in stored, stored
