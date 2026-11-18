from __future__ import annotations

import pytest
import pytest_asyncio

from sora.memory.contract import MemoryCandidate, MemoryEvent
from sora.memory.graphs import build_independent_graphs, build_native_graphs
from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.memory.providers.native.provider import NativeMemoryProvider
from sora.store import apply_migrations, create_engine


@pytest_asyncio.fixture
async def setup(tmp_path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    native = NativeMemoryProvider(engine)
    await native.open()
    independent = IndependentMemoryProvider(tmp_path / "memory.db")
    await independent.open()
    yield engine, native, independent
    await native.close()
    await independent.close()


async def _remember(provider, narrative: str, scope: str) -> None:
    evidence_id = await provider.observe(
        MemoryEvent(kind="turn", source="test", payload={"text": narrative})
    )
    await provider.remember(
        MemoryCandidate(
            type="fact",
            scope=scope,
            privacy="private",
            claim={
                "subject": "用户",
                "predicate": "事实",
                "object": narrative,
                "value": narrative,
            },
            narrative=narrative,
            source=evidence_id,
        )
    )


@pytest.mark.asyncio
async def test_native_graphs(setup) -> None:
    engine, native, _ = setup
    await _remember(native, "用户喜欢咖啡", "private")
    await _remember(native, "群友喜欢茶", "group:1")
    graphs = await build_native_graphs(engine)
    assert len(graphs["ownership"]) == 2
    audiences = {
        tuple(graphs["knowledge"][item_id]) for item_id in graphs["knowledge"]
    }
    assert ("private",) in audiences
    assert ("group:1",) in audiences


@pytest.mark.asyncio
async def test_independent_graphs(setup, tmp_path) -> None:
    _, _, independent = setup
    await _remember(independent, "用户喜欢咖啡", "private")
    graphs = await build_independent_graphs(tmp_path / "memory.db")
    assert len(graphs["ownership"]) == 1
    assert next(iter(graphs["knowledge"].values())) == ["private"]
