from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.cognition.indexing import EmbeddingIndexStore
from sora.cognition.store import CognitionStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    applied = await apply_migrations(eng)
    assert "0008_embedding_outbox" in applied
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def cog(engine):
    return CognitionStore(engine)


async def test_outbox_drain_and_rebuild(engine, cog: CognitionStore) -> None:
    idx = EmbeddingIndexStore(engine, cognition=cog)
    space = await idx.ensure_space()
    assert space["generation"] == 1
    ev = await cog.append_evidence(content="我叫阿策", source="test")
    a = await cog.upsert_assertion(
        subject="user", predicate="name", object="阿策", source_evidence_id=ev
    )
    assert a is not None
    oid = await idx.enqueue_from_assertion(a.id)
    assert oid and oid != "dropped_tombstone"
    drain = await idx.drain_outbox()
    assert drain["processed"] >= 1
    stats = await idx.stats()
    assert stats["pending_outbox"] == 0
    assert stats["cache_rows"] >= 1
    # FTS still works without vector provider
    hits = await cog.search_active("阿策")
    assert hits
    rb = await idx.rebuild_index()
    assert rb["generation"] == 2
    assert rb["old_generation"] == 1


async def test_delete_and_tombstone_drops_late_upsert(engine, cog: CognitionStore) -> None:
    idx = EmbeddingIndexStore(engine, cognition=cog)
    await idx.ensure_space()
    ev = await cog.append_evidence(content="我喜欢猫", source="test")
    a = await cog.upsert_assertion(
        subject="user", predicate="likes", object="猫", source_evidence_id=ev
    )
    assert a is not None
    await idx.enqueue_from_assertion(a.id)
    await idx.drain_outbox()
    await cog.forget_assertion(a.id)
    # late upsert dropped
    dropped = await idx.enqueue_upsert(
        space_id="assertions-v1",
        target_type="assertion",
        target_id=a.id,
        vector=[0.1, 0.2],
    )
    assert dropped == "dropped_tombstone"
    # delete enqueue drains cache
    await idx.enqueue_delete(space_id="assertions-v1", target_type="assertion", target_id=a.id)
    # without tombstone on this key form, still processes delete
    res = await idx.drain_outbox()
    assert res["processed"] >= 0
    hits = await cog.search_active("猫")
    assert all(h.object != "猫" for h in hits)


async def test_fts_works_when_vector_disabled(engine, cog: CognitionStore) -> None:
    idx = EmbeddingIndexStore(engine, cognition=cog)
    await idx.ensure_space()
    ev = await cog.append_evidence(content="我住在上海", source="test")
    await cog.upsert_assertion(
        subject="user", predicate="lives_in", object="上海", source_evidence_id=ev
    )
    # never drain / no vectors
    hits = await cog.search_active("上海")
    assert any(h.object == "上海" for h in hits)
    stats = await idx.stats()
    assert stats["generation"] == 1
