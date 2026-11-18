from __future__ import annotations

import pytest
from sqlalchemy import text

from sora.memory.contract import MemoryCandidate, MemoryQuery
from sora.memory.providers.independent.provider import IndependentMemoryProvider


@pytest.mark.asyncio
async def test_recall_reinforces_the_hit(tmp_path) -> None:
    provider = IndependentMemoryProvider(tmp_path / "memory.db")
    await provider.open()
    item_id = await provider.remember(
        MemoryCandidate(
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
            source="test",
            confidence=0.5,
        )
    )
    assert item_id is not None

    async def _confidence() -> float:
        async with provider._engine.connect() as conn:
            return float(
                (
                    await conn.execute(
                        text("SELECT confidence FROM memory_items WHERE id = :id"),
                        {"id": item_id},
                    )
                ).scalar_one()
            )

    before = await _confidence()
    await provider.recall(MemoryQuery(text="茶", scope="private", budget=4))
    after = await _confidence()
    assert after > before
    await provider.close()

@pytest.mark.asyncio
async def test_reinforce_keeps_strength_above_one(tmp_path) -> None:
    from sora.memory.contract import MemoryEvent

    provider = IndependentMemoryProvider(tmp_path / "memory.db")
    await provider.open()
    evidence = await provider.observe(
        MemoryEvent(kind="turn", source="test", payload={"text": "我喜欢茶"})
    )
    item_id = await provider.remember(
        MemoryCandidate(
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
            confidence=0.5,
        )
    )
    assert item_id is not None
    await provider._store.reinforce([item_id])
    await provider._store.reinforce([item_id])

    async with provider._engine.connect() as conn:
        strength = float(
            (
                await conn.execute(
                    text("SELECT strength FROM memory_items WHERE id = :id"),
                    {"id": item_id},
                )
            ).scalar_one()
        )
    assert strength > 1.0
    await provider.close()
