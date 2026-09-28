from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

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


async def _await_run(store: ConversationStore, run_id: str, tries: int = 600) -> None:
    """Poll until the run reaches a terminal status.

    A bounded poll rather than a fixed sleep: the test then fails on a real timeout
    with a clear message instead of racing the scheduler.
    """
    for _ in range(tries):
        run = await store.get_run(run_id)
        if run is not None and run.status in {
            RunStatus.COMPLETE.value,
            RunStatus.CANCELLED.value,
            RunStatus.ERROR.value,
        }:
            return
        await asyncio.sleep(0.005)
    raise TimeoutError(f"run {run_id} did not reach a terminal status")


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
    # The stream runs as a task; wait for the run to reach a terminal status rather
    # than sleeping a fixed amount. The previous fallback slept 0.2 s and would
    # silently proceed (and then fail confusingly) if the task were not yet tracked.
    await _await_run(store, started["run_id"])
    hist = await store.history(started["conversation_id"])
    roles = [m.role for m in hist]
    assert roles == ["user", "assistant"]
    assistant = hist[-1]
    assert assistant.status == MessageStatus.COMPLETE.value
    assert "你好" in assistant.content
    assert any(t == "conversation.delta" for t, _ in out)
    run = await store.get_run(started["run_id"])
    assert run and run.status == RunStatus.COMPLETE.value
    async with store._engine.connect() as conn:
        evidence = (
            await conn.execute(
                text(
                    "SELECT kind, source, content FROM interaction_evidence "
                    "WHERE run_id = :run_id AND kind = 'assistant_turn'"
                ),
                {"run_id": started["run_id"]},
            )
        ).one()
    assert evidence[0] == "assistant_turn"
    assert evidence[1] == "offline-v1"
    assert evidence[2] == assistant.content


async def test_cancel_stops_and_marks_cancelled(store, events) -> None:
    out, emit = events

    # The model signals when it has produced enough deltas, so the test cancels at a
    # known point instead of after a fixed sleep. The previous version used
    # "await asyncio.sleep(0.12)" to race the stream: how far the stream got in
    # 120 ms depends on machine load, which makes the test flaky by construction.
    produced = asyncio.Event()

    class SignallingModel:
        profile_id = "slow"
        supports_tools = False

        async def stream(self, *, system, history, user_text, tools=None):
            from sora.ports.model import ModelChunk

            for i in range(100):
                yield ModelChunk(text=f"t{i}", done=False)
                if i == 2:
                    produced.set()
                # Still yields slowly, so the run is genuinely mid-stream when the
                # test cancels; the difference is that the test no longer guesses
                # how long that takes.
                await asyncio.sleep(0.01)
            yield ModelChunk(text="", done=True)

    runs = RunController(store, SignallingModel(), emit=emit)
    started = await runs.send(conversation_id=None, text="long")
    await asyncio.wait_for(produced.wait(), timeout=5.0)
    await runs.cancel(started["run_id"])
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
