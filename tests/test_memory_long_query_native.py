from __future__ import annotations

import pytest
import pytest_asyncio

from sora.memory.contract import MemoryCandidate, MemoryEvent, MemoryQuery
from sora.memory.providers.native.provider import NativeMemoryProvider
from sora.store import apply_migrations, create_engine


@pytest_asyncio.fixture
async def memory(tmp_path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    provider = NativeMemoryProvider(engine)
    await provider.open()
    yield provider
    await provider.close()


async def _remember(memory, narrative: str) -> None:
    evidence_id = await memory.observe(
        MemoryEvent(kind="turn", source="test", payload={"text": narrative})
    )
    await memory.remember(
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
            narrative=narrative,
            source=evidence_id,
        )
    )


@pytest.mark.asyncio
async def test_long_query_bigram_fallback_native(memory) -> None:
    await _remember(memory, "用户喜欢喝咖啡")
    result = await memory.recall(
        MemoryQuery(text="用户喜欢喝什么咖啡", scope="private")
    )
    assert result.hits
