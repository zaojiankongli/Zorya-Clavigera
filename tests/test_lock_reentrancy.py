"""RunController._memory_lock must not be re-entered, and must not deadlock.

asyncio.Lock is not reentrant: a coroutine that holds it and then awaits something that
acquires it again hangs silently - no error, no timeout. Two paths take the lock:

* send()          -> _send(), which may call cancel(existing)
* forget_memory() -> which calls cancel() for every active run

cancel() awaits the run's task. So the question is whether the run task can need the
lock. It cannot: _run_stream reads state but never acquires it. That is the invariant
these tests pin, because a later change that makes _run_stream take the lock would turn
every concurrent send into a hang.

These are the two interleavings that would deadlock if the invariant broke, plus a
structural check that the invariant still holds in the source.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.cognition.commit import CognitiveCommitter
from sora.cognition.emotion import AppraisalEmotionStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.cognition.store import CognitionStore
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

RUNS_SOURCE = Path(__file__).resolve().parents[1] / "core" / "src" / "sora" / "runtime" / "runs.py"


class Steady:
    """Streams slowly enough that a turn is genuinely in flight."""

    profile_id = "offline-v1"
    supports_tools = False

    async def stream(self, *, system, history, user_text, tools=None):  # noqa: ANN001
        for i in range(40):
            await asyncio.sleep(0.02)
            yield ModelChunk(text=f"t{i}", done=False)
        yield ModelChunk(text="", done=True)


@pytest_asyncio.fixture
async def controller(tmp_path: Path):
    engine = await create_engine(tmp_path / "lock.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    runs = RunController(
        store,
        Steady(),
        emit=lambda *a, **k: asyncio.sleep(0),
        cognition=CognitionStore(engine),
        emotion=AppraisalEmotionStore(engine),
        relationship=SelfRelationshipStore(engine),
        committer=CognitiveCommitter(engine),
    )
    cid = await store.create_conversation()
    yield runs, store, engine, cid
    await dispose_engine(engine)


async def _settle(store: ConversationStore, run_id: str) -> None:
    for _ in range(600):
        run = await store.get_run(run_id)
        if run is not None and run.status in {"complete", "cancelled", "error"}:
            return
        await asyncio.sleep(0.005)
    raise TimeoutError("run did not settle")


async def test_two_concurrent_sends_do_not_deadlock(controller) -> None:
    """A second send cancels the first; both must finish."""
    runs, store, _engine, cid = controller

    async def one(text: str, delay: float) -> str:
        await asyncio.sleep(delay)
        result = await runs.send(conversation_id=cid, text=text)
        return str(result["run_id"])

    run_ids = await asyncio.wait_for(
        asyncio.gather(one("first", 0.0), one("second", 0.05)), timeout=30.0
    )
    assert len(run_ids) == 2
    statuses = {(await store.get_run(rid)).status for rid in run_ids}  # type: ignore[union-attr]
    # The first is cancelled by the second; the second is streaming or already done.
    assert "cancelled" in statuses, statuses


async def test_forget_during_an_active_turn_does_not_deadlock(controller) -> None:
    """forget_memory holds the lock and cancels runs; the run must not need it."""
    runs, store, _engine, cid = controller

    started = await runs.send(conversation_id=cid, text="我叫阿策")
    await _settle(store, started["run_id"])
    facts = await CognitionStore(store._engine).user_model_facts()  # noqa: SLF001
    if not facts:
        return  # nothing to forget; the other tests cover the lock paths

    async def long_turn() -> None:
        await runs.send(conversation_id=cid, text="讲个长故事")

    async def forget() -> None:
        await asyncio.sleep(0.05)
        await runs.forget_memory(str(facts[0]["id"]))

    await asyncio.wait_for(
        asyncio.gather(long_turn(), forget(), return_exceptions=True), timeout=30.0
    )


def test_run_stream_does_not_acquire_the_memory_lock() -> None:
    """The invariant: the run task never takes _memory_lock.

    cancel() awaits the run task while a caller may hold the lock, so the run task
    acquiring the lock would deadlock. This is checked structurally because the
    interleaving is timing-dependent and cannot be forced reliably.
    """
    lines = RUNS_SOURCE.read_text(encoding="utf-8").splitlines()
    # The run task's own body plus the turn stages it calls (extracted from
    # _run_stream_body; a lock taken there deadlocks the same way).
    for method in (
        "_run_stream",
        "_run_stream_body",
        "_build_memory_context",
        "_tool_context",
        "_record_context_trace",
    ):
        start = next(
            i for i, line in enumerate(lines)
            if line.strip().startswith(f"async def {method}(")
        )
        body: list[str] = []
        for line in lines[start + 1 :]:
            if re.match(r"    (async )?def ", line):
                break
            body.append(line)
        offenders = [line.strip() for line in body if "_memory_lock" in line]
        assert offenders == [], f"{method} now touches _memory_lock: {offenders}"


def test_cancel_does_not_acquire_the_memory_lock() -> None:
    """cancel() is called from inside the lock, so it must not take it again."""
    lines = RUNS_SOURCE.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip().startswith("async def cancel"))
    body: list[str] = []
    for line in lines[start + 1 :]:
        if re.match(r"    (async )?def ", line):
            break
        body.append(line)
    offenders = [line.strip() for line in body if "_memory_lock" in line]
    assert offenders == [], f"cancel now takes _memory_lock: {offenders}"
