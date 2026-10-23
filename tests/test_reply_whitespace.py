"""她的回复不以空行开头（P-124）。

Real 8-turn runs (P-122/P-123) produced replies that STARTED with a newline twice
(「[6] 学做饭 → （空行）嗯，光想挺正常的…」). The bubble then opened with an
empty line before her words: the model's transport whitespace is not something
she said.

This slice trims the EDGES of a reply, in one place (the run controller), so the
streamed bubble, the stored row and the evidence agree:

- **首尾空白不进消息**（前导空行 / 末尾换行）；
- **内部换行保留**（段落还是段落）；
- **只有空白的回复仍然是空回复**（「留白」是允许的，不该变成一句假的话）。

Nothing here runs a Provider.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest_asyncio

from sora.application.conversation import ConversationStore, RunStatus
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


class _ScriptedModel:
    """A model that streams exactly the given pieces."""

    profile_id = "scripted-test-model"
    supports_tools = False

    def __init__(self, pieces: list[str]) -> None:
        self._pieces = pieces

    async def stream(self, **kwargs) -> AsyncIterator[ModelChunk]:  # type: ignore[no-untyped-def]
        for piece in self._pieces:
            yield ModelChunk(text=piece, done=False)
        yield ModelChunk(text="", done=True)


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "reply-whitespace.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    yield engine, store
    await dispose_engine(engine)


async def _run(rig, pieces: list[str]):
    engine, store = rig
    events: list[tuple[str, dict]] = []

    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    controller = RunController(store, _ScriptedModel(pieces), emit)
    conversation_id = await store.create_conversation(title="对话")
    started = await controller.send(conversation_id=conversation_id, text="在吗")
    active = controller._active.get(started["run_id"])
    if active is not None:
        await asyncio.wait_for(active.task, timeout=10)
    rows = await store.history(conversation_id, limit=10)
    assistant = [row for row in rows if row.role == "assistant"]
    return assistant[0], events


async def test_a_leading_newline_never_reaches_the_bubble(rig) -> None:
    """**前导空行被剪掉**：储存的那条和流出去的都不以空白开头。"""

    assistant, events = await _run(rig, ["\n\n", "早啊，阿策。", "\n"])
    assert assistant.content == "早啊，阿策。"
    streamed = [
        str(payload.get("content") or "")
        for kind, payload in events
        if kind == "conversation.message"
        and payload.get("role") == "assistant"
        and payload.get("content")
    ]
    assert streamed, "no assistant message event was emitted"
    for content in streamed:
        assert not content.startswith((" ", "\n", "\t")), content


async def test_internal_blank_lines_survive(rig) -> None:
    """**内部换行保留**：只剪首尾，不把段落压平。"""

    assistant, _events = await _run(rig, ["第一行\n\n", "第二行\n"])
    assert assistant.content == "第一行\n\n第二行"


async def test_a_whitespace_only_reply_stays_empty(rig) -> None:
    """**只有空白的回复仍然是空回复**（留白允许，不许变成一句假话）。"""

    assistant, _events = await _run(rig, [" \n", "\n "])
    assert assistant.content == ""
    assert assistant.status == RunStatus.COMPLETE.value
