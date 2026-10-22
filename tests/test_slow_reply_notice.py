"""慢回时说一句「等一下」——状态行，不是气泡（审计 G-02 的回合内那一半）。

Design source: docs/persona/character.md「**不会 7×24 秒回。她在忙就是忙，
回得慢会说明原因。**」 与语料 `self.busy`（chat.user_interrupt）。

Before: the only slow-reply semantics were the SCHEDULE/busy parking path
(human-pacing A -- outside work hours she does not answer until she is back).
Inside a turn there was NOTHING: a slow first token showed the same grey
「早空正在输入…」 as a fast one, and she never explained the pause.

Why an event and not a message: the assistant row for the turn is created BEFORE
the run starts, so a notice row inserted later would sort against the reply
(after it, not before). The shell already renders a grey status line under her
name, so the honest place for the WORDS is a `conversation.typing` event: no
row, no reply-assembly pollution, no growth.

本文件钉住：

- **慢的首 token → 一条 `conversation.typing`，内容是语料那句**；
- **它不建消息行**（历史里仍然只有 user + 一条 assistant）；
- **首 token 一到就撤销**（不会再补一条迟到的状态行）；
- **快回合不说**；**关掉（0）就完全不说**。

Nothing here runs a Provider.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.application.conversation import ConversationStore, RunStatus
from sora.persona.initiatives import slow_reply_notice
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


class _GatedModel:
    """Waits for the gate before its first chunk (a slow provider)."""

    profile_id = "offline-v1"
    supports_tools = False

    def __init__(self, gate: asyncio.Event) -> None:
        self._gate = gate

    async def stream(self, **kwargs) -> AsyncIterator[ModelChunk]:  # noqa: ANN003
        await self._gate.wait()
        yield ModelChunk(text="在。", done=False)
        yield ModelChunk(text="", done=True)


class _FastModel:
    profile_id = "offline-v1"
    supports_tools = False

    async def stream(self, **kwargs) -> AsyncIterator[ModelChunk]:  # noqa: ANN003
        yield ModelChunk(text="在。", done=True)


@pytest_asyncio.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    eng = await create_engine(tmp_path / "slow-notice.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def _wait_terminal(store: ConversationStore, run_id: str) -> None:
    for _ in range(400):
        run = await store.get_run(run_id)
        if run is not None and run.status in {
            RunStatus.COMPLETE.value,
            RunStatus.CANCELLED.value,
            RunStatus.ERROR.value,
        }:
            return
        await asyncio.sleep(0.005)
    raise TimeoutError("run did not finish")


def _recorder(events: list[tuple[str, dict]]) -> object:
    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    return emit


async def test_a_slow_first_token_says_one_waiting_line(engine: AsyncEngine) -> None:
    """**慢 → 一条状态行**，**不建消息行**，**首 token 到了就不再补**。"""

    store = ConversationStore(engine)
    gate = asyncio.Event()
    events: list[tuple[str, dict]] = []
    controller = RunController(
        store, _GatedModel(gate), _recorder(events), slow_notice_s=0.05
    )
    conversation_id = await store.create_conversation()
    started = await controller.send(conversation_id=conversation_id, text="在吗")

    typing: list[dict] = []
    for _ in range(400):
        typing = [payload for kind, payload in events if kind == "conversation.typing"]
        if typing:
            break
        await asyncio.sleep(0.005)
    assert typing, "a slow first token got no waiting line"
    assert typing[0]["text"] == slow_reply_notice()
    assert "run_id" in typing[0] and "conversation_id" in typing[0]

    # No message row was created by the notice: the reply row was already there.
    rows_before_finish = await store.history(conversation_id, limit=20)
    assert [m.role for m in rows_before_finish] == ["user", "assistant"]

    gate.set()
    await _wait_terminal(store, started["run_id"])
    rows = await store.history(conversation_id, limit=20)
    assert [m.content for m in rows if m.role == "assistant"] == ["在。"]
    typing_after = [payload for kind, payload in events if kind == "conversation.typing"]
    assert len(typing_after) == 1, "the waiting line was repeated after the first byte"


async def test_a_fast_turn_says_nothing_extra(engine: AsyncEngine) -> None:
    """**快回合不说**（负对照：没有慢就不该有这行字）。"""

    store = ConversationStore(engine)
    events: list[tuple[str, dict]] = []
    controller = RunController(
        store, _FastModel(), _recorder(events), slow_notice_s=0.05
    )
    conversation_id = await store.create_conversation()
    started = await controller.send(conversation_id=conversation_id, text="在吗")
    await _wait_terminal(store, started["run_id"])
    assert not [kind for kind, _ in events if kind == "conversation.typing"]


async def test_zero_disables_the_notice(engine: AsyncEngine) -> None:
    """**关掉（0）就完全不说**。"""

    store = ConversationStore(engine)
    gate = asyncio.Event()
    events: list[tuple[str, dict]] = []
    controller = RunController(
        store, _GatedModel(gate), _recorder(events), slow_notice_s=0
    )
    conversation_id = await store.create_conversation()
    started = await controller.send(conversation_id=conversation_id, text="在吗")
    await asyncio.sleep(0.2)
    gate.set()
    await _wait_terminal(store, started["run_id"])
    assert not [kind for kind, _ in events if kind == "conversation.typing"]
