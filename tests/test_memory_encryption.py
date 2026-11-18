from __future__ import annotations

import pytest

from sora.memory.contract import MemoryCandidate
from sora.memory.providers.independent.provider import IndependentMemoryProvider


async def _write(provider: IndependentMemoryProvider) -> None:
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


@pytest.mark.asyncio
async def test_independent_memory_file_is_encrypted_at_rest(tmp_path) -> None:
    db_path = tmp_path / "memory.db"
    key = b"k" * 32
    provider = IndependentMemoryProvider(db_path, vault_key=key)
    await provider.open()
    await _write(provider)
    await provider.close()

    assert not db_path.exists()
    assert (tmp_path / "memory.db.enc").exists()

    reopened = IndependentMemoryProvider(db_path, vault_key=key)
    await reopened.open()
    stats = await reopened.stats()
    assert stats.items == 1
    await reopened.close()
