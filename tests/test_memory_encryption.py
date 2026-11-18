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

@pytest.mark.asyncio
async def test_stale_encrypted_copy_does_not_overwrite_newer_plaintext(
    tmp_path,
) -> None:
    db_path = tmp_path / "memory.db"
    key = b"k" * 32
    provider = IndependentMemoryProvider(db_path, vault_key=key)
    await provider.open()
    await _write(provider)
    await provider.close()

    # 崩溃现场：明文比密文新，说明上次没有走到 close()。
    reopened = IndependentMemoryProvider(db_path, vault_key=key)
    await reopened.open()
    await _write(reopened)
    await reopened._engine.dispose()
    reopened._engine = None
    reopened._store = None
    newer = db_path.stat().st_mtime
    encrypted = (tmp_path / "memory.db.enc").stat().st_mtime
    assert newer > encrypted

    again = IndependentMemoryProvider(db_path, vault_key=key)
    await again.open()
    stats = await again.stats()
    await again.close()
    assert stats.items == 1
