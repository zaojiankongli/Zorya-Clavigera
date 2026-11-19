from __future__ import annotations

import asyncio

import pytest
import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.cognition.store import CognitionStore
from sora.memory.contract import MemoryCandidate
from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


class CapturingModel:
    profile_id = "configured-test-model"
    supports_tools = False

    def __init__(self) -> None:
        self.calls: list[dict] = []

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

    model = CapturingModel()
    provider = IndependentMemoryProvider(tmp_path / "memory.db")
    await provider.open()
    runs = RunController(
        ConversationStore(engine),
        model,
        emit,
        cognition=CognitionStore(engine),
        memory=provider,
        memory_inject=True,
    )
    yield provider, model, runs
    for run_id in list(runs._active):
        await runs.cancel(run_id)
    await provider.close()
    await dispose_engine(engine)


def _candidate(narrative: str, scope: str) -> MemoryCandidate:
    return MemoryCandidate(
        type="fact",
        scope=scope,
        privacy="public" if scope == "world" else "private",
        claim={
            "subject": "world" if scope == "world" else "用户",
            "predicate": "claim",
            "object": narrative,
            "value": narrative,
        },
        narrative=narrative,
        source="test",
        confidence=0.9,
    )


@pytest.mark.asyncio
async def test_a_group_turn_reads_world_but_not_private_memory(setup) -> None:
    provider, model, runs = setup
    assert await provider.remember(_candidate("用户喜欢咖啡豆", "private")) is not None
    assert await provider.remember(_candidate("茶和咖啡都是饮品", "world")) is not None

    started = await runs.send(
        conversation_id=None,
        text="茶和咖啡",
        memory_scope="group:999",
    )
    active = runs._active.get(started["run_id"])
    assert active is not None
    await asyncio.wait_for(active.task, timeout=10)

    system = str(model.calls[-1]["system"])
    assert "茶和咖啡都是饮品" in system
    assert "用户喜欢咖啡豆" not in system

@pytest.mark.asyncio
async def test_a_private_turn_reads_world_but_not_group_memory(setup) -> None:
    provider, model, runs = setup
    assert await provider.remember(_candidate("用户喜欢爬山", "private")) is not None
    assert await provider.remember(_candidate("茶和咖啡都是饮品", "world")) is not None
    assert (
        await provider.remember(_candidate("群友喜欢普洱", "group:999")) is not None
    )

    started = await runs.send(
        conversation_id=None,
        text="茶和咖啡",
        memory_scope="private",
    )
    active = runs._active.get(started["run_id"])
    assert active is not None
    await asyncio.wait_for(active.task, timeout=10)

    system = str(model.calls[-1]["system"])
    assert "茶和咖啡都是饮品" in system
    assert "群友喜欢普洱" not in system


@pytest.mark.asyncio
async def test_low_confidence_world_claim_is_not_injected(setup) -> None:
    provider, model, runs = setup
    low = MemoryCandidate(
        type="fact",
        scope="world",
        privacy="public",
        claim={
            "subject": "world",
            "predicate": "claim",
            "object": "低置信度传闻",
            "value": "低置信度传闻",
        },
        narrative="低置信度传闻",
        source="test",
        confidence=0.2,
    )
    high = MemoryCandidate(
        type="fact",
        scope="world",
        privacy="public",
        claim={
            "subject": "world",
            "predicate": "claim",
            "object": "高置信度常识",
            "value": "高置信度常识",
        },
        narrative="高置信度常识",
        source="test",
        confidence=0.9,
    )
    await provider.remember(low)
    await provider.remember(high)
    started = await runs.send(
        conversation_id=None, text="常识", memory_scope="private"
    )
    active = runs._active.get(started["run_id"])
    assert active is not None
    await asyncio.wait_for(active.task, timeout=10)
    system = str(model.calls[-1]["system"])
    assert "高置信度常识" in system
    assert "低置信度传闻" not in system


@pytest.mark.asyncio
async def test_injected_world_memory_carries_its_source(setup) -> None:
    provider, model, runs = setup
    assert await provider.remember(_candidate("茶和咖啡都是饮品", "world")) is not None
    started = await runs.send(
        conversation_id=None, text="茶和咖啡", memory_scope="private"
    )
    active = runs._active.get(started["run_id"])
    assert active is not None
    await asyncio.wait_for(active.task, timeout=10)
    system = str(model.calls[-1]["system"])
    assert "茶和咖啡都是饮品（公开知识）" in system
