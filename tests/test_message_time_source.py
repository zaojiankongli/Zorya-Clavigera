"""一条消息的时间只能有一个来源（P-57）。

壳侧曾经是**两个来源**：历史读的是 Core 那一行的 `created_at`（她开始写这个气泡的时刻），
而**实时**的气泡用的是**事件到达壳的那一刻**（客户端自己盖的章）。于是同一条消息在
「正在聊」与「刷新之后」显示的时间不一样——差的是模型从开口到写完的那段时间。

这一片让 Core 把它自己那一行的 `created_at` 带在事件里（终态 delta、完成的消息事件、
出错/取消的终态），壳优先用它。**一个事实，一个来源**。

本文件钉住：

- 终态 delta 带的那枚时间戳 == 历史读出来的那一枚（同一个值，不是「差不多」）；
- 完成的消息事件带同一枚；
- `complete_run` / `set_message_status` 把这一行的 `created_at` 还回来（不额外多发一条 SQL ——
  终态写在热路径上）；
- 壳侧优先用 Core 的那枚，而不是事件到达的时刻。

Nothing here runs a Provider.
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

REPO = Path(__file__).resolve().parents[1]
COMPOSABLE = REPO / "shell" / "src" / "composables" / "useCompanion.ts"


class SlowModel:
    """One short reply, streamed like the real thing."""

    profile_id = "offline-v1"
    supports_tools = False

    async def stream(self, *, system, history, user_text, tools=None):  # noqa: ANN001
        yield ModelChunk(text="她在写一句话。", done=False)
        yield ModelChunk(text="", done=True)


@pytest_asyncio.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    eng = await create_engine(tmp_path / "time.db")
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


async def test_the_terminal_delta_carries_the_rows_own_stamp(engine: AsyncEngine) -> None:
    """The live bubble and the reloaded history must show the SAME time."""
    store = ConversationStore(engine)
    events: list[tuple[str, dict]] = []

    async def _emit(mtype: str, payload: dict) -> None:
        events.append((mtype, dict(payload)))

    controller = RunController(store, SlowModel(), emit=_emit)
    cid = await store.create_conversation()
    result = await controller.send(conversation_id=cid, text="说句话")
    await _wait_terminal(store, result["run_id"])

    rows = await store.history(cid, limit=20)
    assistant = [m for m in rows if m.role == "assistant"][-1]
    assert assistant.created_at, "the history row must carry a stamp"

    deltas = [p for mtype, p in events if mtype == "conversation.delta" and p.get("done")]
    assert deltas, "the run must have ended with a terminal delta"
    assert deltas[-1].get("created_at") == assistant.created_at, (
        "the terminal delta must carry the row's own stamp -- otherwise the shell"
        " falls back to the moment the event ARRIVED, and the time on the message"
        " changes when the page is reloaded"
    )

    messages = [p for mtype, p in events if mtype == "conversation.message"]
    assert messages, "the run must have emitted the completed message"
    assert messages[-1].get("created_at") == assistant.created_at


async def test_complete_run_hands_back_the_rows_stamp(engine: AsyncEngine) -> None:
    """The terminal write returns the stamp without an extra statement."""
    store = ConversationStore(engine)
    cid = await store.create_conversation()
    run_id = await store.create_run(conversation_id=cid, provider_profile="offline-v1")
    message_id = await store.insert_message(
        conversation_id=cid,
        role="assistant",
        content="",
        status=MessageStatus.STREAMING.value,
        run_id=run_id,
    )

    completed = await store.complete_run(
        run_id=run_id,
        message_id=message_id,
        conversation_id=cid,
        content="完整回复",
        source="offline-v1",
    )
    assert completed.evidence_id

    rows = await store.history(cid, limit=5)
    assistant = [m for m in rows if m.id == message_id][0]
    assert completed.message_created_at == assistant.created_at, (
        "the value handed back must be the row's own stamp"
    )


async def test_set_message_status_hands_back_the_rows_stamp(engine: AsyncEngine) -> None:
    """The split-bubble path settles a row and needs the same stamp."""
    store = ConversationStore(engine)
    cid = await store.create_conversation()
    message_id = await store.insert_message(
        conversation_id=cid,
        role="assistant",
        content="第一段",
        status=MessageStatus.STREAMING.value,
    )

    stamp = await store.set_message_status(message_id, MessageStatus.COMPLETE.value)
    rows = await store.history(cid, limit=5)
    assistant = [m for m in rows if m.id == message_id][0]
    assert stamp == assistant.created_at


def test_the_shell_prefers_the_core_stamp() -> None:
    """The shell must not stamp the arrival time when Core sent its own."""
    source = COMPOSABLE.read_text(encoding="utf-8")
    assert "p.created_at" in source, (
        "the terminal delta carries Core's stamp; the shell has to use it"
    )
    assert "if (stamped) message.at = stamped;" in source, (
        "the live bubble must take Core's stamp, not the arrival time"
    )
