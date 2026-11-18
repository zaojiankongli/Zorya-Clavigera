from __future__ import annotations

import pytest

from sora.memory.contract import ForgetRequest, MemoryCandidate, MemoryQuery
from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.memory.suppress import suppression_topic


def test_suppression_topic_extracts_object() -> None:
    assert suppression_topic("不要再提茶") == "茶"
    assert suppression_topic("别再提那件事了") == "那件事了"
    assert suppression_topic("今天天气不错") is None


@pytest.mark.asyncio
async def test_suppression_hides_matching_memory(tmp_path) -> None:
    provider = IndependentMemoryProvider(tmp_path / "memory.db")
    await provider.open()
    await provider.remember(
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
            confidence=0.9,
        )
    )
    await provider.forget(
        ForgetRequest(suppress=True, topic="茶", scope="private")
    )
    result = await provider.recall(
        MemoryQuery(text="茶", scope="private", budget=4)
    )
    assert result.hits == ()
    await provider.close()
