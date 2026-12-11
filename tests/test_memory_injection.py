from __future__ import annotations

import asyncio

import pytest
import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.cognition.store import CognitionStore
from sora.memory.contract import MemoryCandidate, MemoryEvent
from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


class CapturingModel:
    profile_id = "configured-test-model"
    supports_tools = False

    def __init__(self) -> None:
        self.calls = []

    async def stream(self, **kwargs):
        self.calls.append(kwargs)
        yield ModelChunk(text="收到。", done=True)


@pytest_asyncio.fixture
async def setup(tmp_path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    events = []

    async def emit(kind, payload):
        events.append((kind, payload))

    store = ConversationStore(engine)
    cog = CognitionStore(engine)
    model = CapturingModel()
    provider = IndependentMemoryProvider(tmp_path / "memory.db")
    await provider.open()
    runs = RunController(
        store,
        model,
        emit,
        cognition=cog,
        memory=provider,
        memory_inject=True,
    )
    yield store, provider, model, runs
    for rid in list(runs._active):
        await runs.cancel(rid)
    await provider.close()
    await dispose_engine(engine)


async def _finish(runs, started) -> None:
    active = runs._active.get(started["run_id"])
    if active:
        await asyncio.wait_for(active.task, timeout=5)


@pytest.mark.asyncio
async def test_memory_injection_reaches_the_prompt(setup) -> None:
    store, provider, model, runs = setup
    evidence_id = await provider.observe(
        MemoryEvent(kind="turn", source="test", payload={"text": "用户喜欢喝咖啡"})
    )
    await provider.remember(
        MemoryCandidate(
            type="fact",
            scope="private",
            privacy="private",
            claim={
                "subject": "用户",
                "predicate": "喜欢",
                "object": "咖啡",
                "value": "咖啡",
            },
            narrative="用户喜欢喝咖啡",
            source=evidence_id,
            confidence=0.9,
        )
    )
    cid = await store.create_conversation()
    started = await runs.send(conversation_id=cid, text="咖啡")
    await _finish(runs, started)
    assert model.calls
    assert "用户喜欢喝咖啡" in model.calls[0]["system"]
