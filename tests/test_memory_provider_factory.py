from __future__ import annotations

import pytest

from sora.memory.contract import MemoryCandidate, MemoryQuery
from sora.memory.runtime import build_memory_provider
from sora.store import apply_migrations, create_engine


@pytest.mark.asyncio
async def test_factory_builds_native_and_independent(tmp_path) -> None:
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    native = build_memory_provider("native", engine)
    await native.open()
    try:
        assert await native.health() is True
    finally:
        await native.close()

    independent = build_memory_provider(
        "independent", db_path=tmp_path / "memory-independent.db"
    )
    await independent.open()
    try:
        assert await independent.health() is True
        item_id = await independent.remember(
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
        result = await independent.recall(
            MemoryQuery(text="咖啡", scope="private")
        )
        assert result.hits
    finally:
        await independent.close()

    with pytest.raises(ValueError):
        build_memory_provider("unknown")
    with pytest.raises(ValueError):
        build_memory_provider("independent")
