from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.conversation import ConversationStore, MessageStatus, RunStatus
from sora.ports.model import OfflineModel, build_model
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    cs = ConversationStore(engine)
    await cs.ensure_schema()
    yield cs
    await dispose_engine(engine)


@pytest.fixture
def events():
    out: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        out.append((type_, payload))

    return out, emit


async def test_send_streams_and_completes(store, events) -> None:
    out, emit = events
    runs = RunController(store, OfflineModel(), emit=emit)
    started = await runs.send(conversation_id=None, text="你好")
    # wait for stream task
    active = runs._active.get(started["run_id"])
    if active:
        await active.task
    else:
        await asyncio.sleep(0.2)
    hist = await store.history(started["conversation_id"])
    roles = [m.role for m in hist]
    assert roles == ["user", "assistant"]
    assistant = hist[-1]
    assert assistant.status == MessageStatus.COMPLETE.value
    assert "你好" in assistant.content
    assert any(t == "conversation.delta" for t, _ in out)
    run = await store.get_run(started["run_id"])
    assert run and run.status == RunStatus.COMPLETE.value


async def test_cancel_stops_and_marks_cancelled(store, events) -> None:
    out, emit = events

    # Slow offline-like model
    class SlowModel:
        profile_id = "slow"
        supports_tools = False

        async def stream(self, *, system, history, user_text, tools=None):
            from sora.ports.model import ModelChunk

            for i in range(100):
                yield ModelChunk(text=f"t{i}", done=False)
                await asyncio.sleep(0.05)
            yield ModelChunk(text="", done=True)

    runs = RunController(store, SlowModel(), emit=emit)
    started = await runs.send(conversation_id=None, text="long")
    await asyncio.sleep(0.12)
    await runs.cancel(started["run_id"])
    await asyncio.sleep(0.15)
    run = await store.get_run(started["run_id"])
    assert run and run.status == RunStatus.CANCELLED.value
    hist = await store.history(started["conversation_id"])
    assistant = [m for m in hist if m.role == "assistant"][0]
    assert assistant.status == MessageStatus.CANCELLED.value
    # No further complete after cancel
    assert not any(
        p.get("status") == RunStatus.COMPLETE.value and p.get("run_id") == started["run_id"]
        for t, p in out
        if t == "conversation.run_state"
    )


async def test_history_survives(store) -> None:
    cid = await store.create_conversation(title="t")
    await store.insert_message(conversation_id=cid, role="user", content="a")
    await store.insert_message(conversation_id=cid, role="assistant", content="b")
    rows = await store.history(cid)
    assert [m.content for m in rows] == ["a", "b"]


async def test_save_note_idempotent(store, events, tmp_path: Path) -> None:
    out, emit = events
    runs = RunController(store, OfflineModel(), emit=emit)
    notes = tmp_path / "notes"
    r1 = await runs.run_save_note(notes_dir=notes, text="hello", idempotency_key="op-1")
    r2 = await runs.run_save_note(notes_dir=notes, text="hello", idempotency_key="op-1")
    assert r1["duplicate"] is False
    assert r2["duplicate"] is True
    files = list(notes.glob("*.json"))
    assert len(files) == 1


def test_offline_model_profile() -> None:
    assert build_model("offline").profile_id == "offline-v1"
