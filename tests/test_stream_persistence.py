"""Streaming persistence: the batched writer must not lose text.

The run loop coalesces model deltas and flushes them on a short interval, so a
long reply costs a handful of transactions instead of one per delta. The
behaviour that must survive is the crash-recovery one: a cancelled or interrupted
run keeps the partial reply it already showed, and a completed run stores the
whole reply exactly once.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.application.conversation import ConversationStore, MessageStatus, RunStatus
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


class SlowModel:
    """Streams short deltas with a delay so cancellation lands mid-stream."""

    profile_id = "offline-v1"
    supports_tools = False

    def __init__(self, deltas: list[str], delay: float = 0.0) -> None:
        self._deltas = deltas
        self._delay = delay

    async def stream(self, *, system, history, user_text, tools=None):  # noqa: ANN001
        for delta in self._deltas:
            if self._delay:
                await asyncio.sleep(self._delay)
            yield ModelChunk(text=delta, done=False)
        yield ModelChunk(text="", done=True)


class CountingStore(ConversationStore):
    """Counts append_message_content calls to prove the batching is real."""

    def __init__(self, engine: AsyncEngine) -> None:
        super().__init__(engine)
        self.appends = 0
        self.completions = 0

    async def append_message_content(self, message_id: str, delta: str) -> None:
        self.appends += 1
        await super().append_message_content(message_id, delta)

    async def complete_run(self, **kwargs):  # noqa: ANN003
        self.completions += 1
        return await super().complete_run(**kwargs)


@pytest_asyncio.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    eng = await create_engine(tmp_path / "stream.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def _wait_terminal(store: ConversationStore, run_id: str, tries: int = 400) -> None:
    for _ in range(tries):
        run = await store.get_run(run_id)
        if run is not None and run.status in {
            RunStatus.COMPLETE.value,
            RunStatus.CANCELLED.value,
            RunStatus.ERROR.value,
        }:
            return
        await asyncio.sleep(0.005)
    raise TimeoutError("run did not finish")


async def test_completed_stream_stores_the_whole_reply_exactly_once(
    engine: AsyncEngine,
) -> None:
    deltas = [f"第{i}段。" for i in range(40)]
    store = CountingStore(engine)
    controller = RunController(store, SlowModel(deltas), emit=lambda *a, **k: asyncio.sleep(0))
    cid = await store.create_conversation()

    result = await controller.send(conversation_id=cid, text="讲个长故事")
    await _wait_terminal(store, result["run_id"])

    rows = await store.history(cid, limit=20)
    message = [m for m in rows if m.role == "assistant"][-1]
    assert message.status == MessageStatus.COMPLETE.value
    # No duplication: the final content is written once from the assembled text.
    assert message.content == "".join(deltas)
    # Batching actually happened: far fewer writes than deltas.
    assert store.appends < len(deltas), f"{store.appends} appends for {len(deltas)} deltas"
    assert store.completions == 1


async def test_cancelled_stream_keeps_the_partial_reply(engine: AsyncEngine) -> None:
    """Cancellation must not lose the text the user already saw."""
    deltas = [f"第{i}段。" for i in range(40)]
    store = ConversationStore(engine)
    controller = RunController(
        store, SlowModel(deltas, delay=0.05), emit=lambda *a, **k: asyncio.sleep(0)
    )
    cid = await store.create_conversation()

    result = await controller.send(conversation_id=cid, text="讲个长故事")
    await asyncio.sleep(1.0)
    await controller.cancel(result["run_id"])

    rows = await store.history(cid, limit=20)
    message = [m for m in rows if m.role == "assistant"][-1]
    assert message.status == MessageStatus.CANCELLED.value
    assert message.content, "cancellation lost the partial reply"
    assert len(message.content) < len("".join(deltas)), "stream should be incomplete"


async def test_partial_reply_survives_a_restart(engine: AsyncEngine) -> None:
    """A restart keeps partial content and still refuses to call it complete."""
    deltas = [f"第{i}段。" for i in range(40)]
    store = ConversationStore(engine)
    controller = RunController(
        store, SlowModel(deltas, delay=0.05), emit=lambda *a, **k: asyncio.sleep(0)
    )
    cid = await store.create_conversation()
    result = await controller.send(conversation_id=cid, text="讲个长故事")
    await asyncio.sleep(1.0)
    await controller.cancel(result["run_id"])

    before = [m for m in await store.history(cid, limit=20) if m.role == "assistant"][-1]
    assert before.content

    await store.recover_incomplete_after_restart()
    after = [m for m in await store.history(cid, limit=20) if m.role == "assistant"][-1]
    assert after.content == before.content
    assert after.status != MessageStatus.COMPLETE.value
