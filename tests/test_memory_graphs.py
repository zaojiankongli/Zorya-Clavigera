from __future__ import annotations

import pytest
import pytest_asyncio

from sora.memory.contract import MemoryCandidate, MemoryEvent
from sora.memory.graphs import build_independent_graphs
from sora.memory.providers.independent.provider import IndependentMemoryProvider


@pytest_asyncio.fixture
async def independent(tmp_path):
    provider = IndependentMemoryProvider(tmp_path / "memory.db")
    await provider.open()
    yield provider
    await provider.close()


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
async def test_independent_graphs(independent) -> None:
    await _remember(independent, "用户喜欢咖啡", "private")
    await _remember(independent, "群友喜欢茶", "group:1")
    graphs = await build_independent_graphs(independent._db_path)
    assert len(graphs["ownership"]) == 2
    audiences = {
        tuple(graphs["knowledge"][item_id]) for item_id in graphs["knowledge"]
    }
    assert ("private",) in audiences
    assert ("group:1",) in audiences
