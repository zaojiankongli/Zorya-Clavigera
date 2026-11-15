"""检索降级要留警告：她「忘了」与「检索坏了」是两件事。"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest_asyncio

from sora.cognition.indexing import EmbeddingIndexStore
from sora.store import apply_migrations, create_engine, dispose_engine


class _BrokenEmbedding:
    profile_id = "broken"
    dim = 8

    async def embed(self, text: str):
        raise RuntimeError("embedding gateway offline")


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "retrieval-reading.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_a_failed_dim_probe_is_logged(engine, monkeypatch, caplog) -> None:
    """探针失败仍然返回 None（写入照常），但日志里要看得出是探针坏了。"""

    import sora.config as config

    monkeypatch.setitem(config.PROVIDER_STATUS, "embedding", "openai-compatible-default")
    store = EmbeddingIndexStore(engine, embedding=_BrokenEmbedding())
    with caplog.at_level(logging.WARNING):
        dim = await store._provider_vector_dim()

    assert dim is None
    assert "indexing: embedding dim probe failed" in caplog.text
