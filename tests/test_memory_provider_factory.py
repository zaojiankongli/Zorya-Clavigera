from __future__ import annotations

import pytest

from sora.memory.contract import MemoryCandidate, MemoryQuery
from sora.memory.runtime import MEMORY_PROVIDERS, build_memory_provider


@pytest.mark.asyncio
async def test_the_factory_builds_the_only_provider(tmp_path) -> None:
    """工厂只认识 independent；「native」不再是一条可用的实现。"""
    assert MEMORY_PROVIDERS == ("independent",)

    provider = build_memory_provider(
        "independent", db_path=tmp_path / "memory-independent.db"
    )
    await provider.open()
    try:
        assert await provider.health() is True
        item_id = await provider.remember(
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
                source="test",
            )
        )
        assert item_id is not None
        result = await provider.recall(MemoryQuery(text="咖啡", scope="private"))
        assert result.hits
    finally:
        await provider.close()

    with pytest.raises(ValueError):
        build_memory_provider("native")
    with pytest.raises(ValueError):
        build_memory_provider("unknown")
    with pytest.raises(ValueError):
        build_memory_provider("independent")
