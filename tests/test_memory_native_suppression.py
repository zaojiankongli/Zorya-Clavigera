from __future__ import annotations

import pytest
import pytest_asyncio

from sora.memory.contract import ForgetRequest, MemoryQuery
from sora.memory.providers.native.provider import NativeMemoryProvider
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def setup(tmp_path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    provider = NativeMemoryProvider(engine)
    await provider.open()
    yield provider
    await provider.close()
    await dispose_engine(engine)


@pytest.mark.asyncio
async def test_native_suppression_keeps_the_fact_and_hides_it(setup) -> None:
    provider = setup
    evidence = await provider.observe(
        __import__("sora.memory.contract", fromlist=["MemoryEvent"]).MemoryEvent(
            kind="turn",
            source="test",
            payload={"text": "我喜欢茶"},
        )
    )
    item_id = await provider.remember(
        __import__("sora.memory.contract", fromlist=["MemoryCandidate"]).MemoryCandidate(
            type="fact",
            scope="private",
            privacy="private",
            claim={
                "subject": "用户",
                "predicate": "喜欢",
                "object": "茶",
                "value": "茶",
            },
            narrative="用户喜欢茶",
            source=evidence,
            confidence=0.9,
        )
    )
    assert item_id is not None

    result = await provider.forget(
        ForgetRequest(suppress=True, topic="茶", scope="private")
    )
    assert result.mode == "suppress"
    assert result.removed == 0

    stats = await provider.stats()
    assert stats.items == 1

    recalled = await provider.recall(
        MemoryQuery(text="茶", scope="private", budget=4)
    )
    assert recalled.hits == ()


@pytest.mark.asyncio
async def test_native_bare_forget_is_refused(setup) -> None:
    provider = setup
    with pytest.raises(ValueError):
        await provider.forget(ForgetRequest())
