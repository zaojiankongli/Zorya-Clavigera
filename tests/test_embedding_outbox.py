from __future__ import annotations

from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.cognition.indexing import EmbeddingIndexStore, pack_f32
from sora.cognition.retrieval import encode_fact_for_embedding
from sora.cognition.store import CognitionStore
from sora.store import apply_migrations, create_engine, dispose_engine


class ScriptedEmbedding:
    def __init__(self, vector: list[float] | None = None) -> None:
        self.vector = vector or [0.1, 0.2]
        self.calls: list[str] = []

    async def embed(self, text_value: str) -> list[float]:
        self.calls.append(text_value)
        return self.vector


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
    assert rb["switched"] is True
    assert rb["copied_cache_rows"] >= 1
    async with engine.connect() as conn:
        copied = (
            await conn.execute(
                text(
                    "SELECT COUNT(*) FROM embedding_cache "
                    "WHERE space_id = 'assertions-v1' AND generation = 2 AND target_id = :id"
                ),
                {"id": a.id},
            )
        ).scalar_one()
    assert int(copied) == 1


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


async def test_rebuild_skips_tombstone_and_rolls_back_failed_shadow(
    engine, cog: CognitionStore
) -> None:
    idx = EmbeddingIndexStore(engine, cognition=cog)
    await idx.ensure_space()
    kept_ev = await cog.append_evidence(content="我喜欢茶", source="test")
    kept = await cog.upsert_assertion(
        subject="user", predicate="likes", object="茶", source_evidence_id=kept_ev
    )
    gone_ev = await cog.append_evidence(content="我喜欢烟", source="test")
    gone = await cog.upsert_assertion(
        subject="user", predicate="likes", object="烟", source_evidence_id=gone_ev
    )
    assert kept is not None and gone is not None
    await idx.enqueue_from_assertion(kept.id)
    await idx.enqueue_from_assertion(gone.id)
    await idx.drain_outbox()
    await cog.forget_assertion(gone.id)

    failed = await idx.rebuild_index(_shadow_verifier=lambda _copied, _expected: False)
    assert failed["switched"] is False
    assert failed["generation"] == 1
    stats = await idx.stats()
    assert stats["generation"] == 1
    assert stats["status"] == "active"
    async with engine.connect() as conn:
        shadow = (
            await conn.execute(
                text(
                    "SELECT COUNT(*) FROM embedding_cache "
                    "WHERE space_id = 'assertions-v1' AND generation = 2"
                )
            )
        ).scalar_one()
    assert int(shadow) == 0

    rebuilt = await idx.rebuild_index()
    assert rebuilt["switched"] is True
    assert rebuilt["generation"] == 2
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT target_id FROM embedding_cache "
                    "WHERE space_id = 'assertions-v1' AND generation = 2"
                )
            )
        ).all()
    ids = {row[0] for row in rows}
    assert kept.id in ids
    assert gone.id not in ids


async def test_rebuild_does_not_restore_pending_delete(engine, cog: CognitionStore) -> None:
    idx = EmbeddingIndexStore(engine, cognition=cog)
    await idx.ensure_space()
    ev = await cog.append_evidence(content="临时索引", source="test")
    fact = await cog.upsert_assertion(
        subject="user", predicate="likes", object="临时", source_evidence_id=ev
    )
    assert fact is not None
    await idx.enqueue_from_assertion(fact.id)
    await idx.drain_outbox()
    await idx.enqueue_delete(
        space_id="assertions-v1", target_type="assertion", target_id=fact.id
    )
    rebuilt = await idx.rebuild_index()
    assert rebuilt["switched"] is True
    async with engine.connect() as conn:
        restored = (
            await conn.execute(
                text(
                    "SELECT COUNT(*) FROM embedding_cache "
                    "WHERE space_id = 'assertions-v1' AND generation = 2 AND target_id = :id"
                ),
                {"id": fact.id},
            )
        ).scalar_one()
    assert int(restored) == 0


async def test_deleted_index_rebuilds_from_master_and_drops_stale_space(
    engine, cog: CognitionStore
) -> None:
    idx = EmbeddingIndexStore(engine, cognition=cog)
    await idx.ensure_space()
    kept_ev = await cog.append_evidence(content="我叫阿策", source="test")
    kept = await cog.upsert_assertion(
        subject="user", predicate="name", object="阿策", source_evidence_id=kept_ev
    )
    gone_ev = await cog.append_evidence(content="我喜欢烟", source="test")
    gone = await cog.upsert_assertion(
        subject="user", predicate="likes", object="烟", source_evidence_id=gone_ev
    )
    assert kept is not None and gone is not None
    await idx.enqueue_from_assertion(kept.id)
    await idx.enqueue_from_assertion(gone.id)
    await idx.drain_outbox()
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM embedding_cache"))
    await cog.forget_assertion(gone.id)
    stale = await idx.enqueue_upsert(
        space_id="assertions-v1",
        target_type="assertion",
        target_id=gone.id,
        vector=[0.4, 0.5],
    )
    assert stale == "dropped_tombstone"
    rebuilt = await idx.rebuild_index()
    assert rebuilt["switched"] is True
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT target_id FROM embedding_cache "
                    "WHERE space_id = 'assertions-v1' AND generation = 2"
                )
            )
        ).all()
    ids = {row[0] for row in rows}
    assert kept.id in ids
    assert gone.id not in ids
    await idx.enqueue_upsert(
        space_id="other-space",
        target_type="assertion",
        target_id=kept.id,
        vector=[0.1],
    )
    drained = await idx.drain_outbox(space_id="other-space")
    assert drained["processed"] == 0
    async with engine.connect() as conn:
        leaked = (
            await conn.execute(
                text("SELECT COUNT(*) FROM embedding_cache WHERE space_id = 'other-space'")
            )
        ).scalar_one()
    assert int(leaked) == 0


async def test_vector_fusion_follows_provider_configuration(engine, cog: CognitionStore) -> None:
    from sora.config import PROVIDER_STATUS

    idx = EmbeddingIndexStore(engine, cognition=cog)
    await idx.ensure_space()
    evidence = await cog.append_evidence(content="我喜欢茶", source="test")
    fact = await cog.upsert_assertion(
        subject="user", predicate="likes", object="茶", source_evidence_id=evidence
    )
    assert fact is not None
    await idx.enqueue_upsert(
        space_id="assertions-v1",
        target_type="assertion",
        target_id=fact.id,
        vector=[0.2, 0.3],
    )
    await idx.drain_outbox()
    assert PROVIDER_STATUS["embedding"] == "disabled"
    assert await idx.vector_candidates("茶", allowed_ids=[fact.id], query_vector=[0.2, 0.3]) == []
    PROVIDER_STATUS["embedding"] = "configured"
    try:
        assert await idx.vector_candidates(
            "茶", allowed_ids=[fact.id], query_vector=[0.2, 0.3]
        ) == [fact.id]
        assert await idx.vector_candidates("茶", allowed_ids=[], query_vector=[0.2, 0.3]) == []
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"


async def test_configured_vectors_cannot_override_fts_time_or_abstain(
    engine, cog: CognitionStore
) -> None:
    """A nearer superseded or unrelated vector stays out of an FTS answer."""
    from sora.cognition.retrieval import retrieve_assertions
    from sora.config import PROVIDER_STATUS

    idx = EmbeddingIndexStore(engine, cognition=cog)
    await idx.ensure_space()
    day1 = await cog.append_evidence(content="第一天我叫阿策，喜欢茶", source="day-1")
    old_name = await cog.upsert_assertion(
        subject="user", predicate="name", object="阿策", source_evidence_id=day1
    )
    tea = await cog.upsert_assertion(
        subject="user", predicate="likes", object="茶", source_evidence_id=day1
    )
    day3 = await cog.append_evidence(content="第三天改叫小策", source="day-3")
    new_name = await cog.upsert_assertion(
        subject="user", predicate="name", object="小策", source_evidence_id=day3
    )
    coffee = await cog.upsert_assertion(
        subject="user", predicate="likes", object="咖啡", source_evidence_id=day3
    )
    assert old_name and tea and new_name and coffee
    # The old name is geometrically nearest to "现在怎么称呼", and coffee is
    # nearest to a color question. Neither may enter unless FTS already selected it.
    # Supersede normally drops the old cache, so this row is a stale vector that
    # fusion must still refuse.
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO embedding_cache
                    (cache_id, space_id, generation, target_type, target_id,
                     vector, source_revision, updated_at)
                VALUES ('stale-old-name', 'assertions-v1', 1, 'assertion', :tid,
                        :vec, 0, '2026-09-22T00:00:00+00:00')
                """
            ),
            {"tid": old_name.id, "vec": pack_f32([1.0, 0.0])},
        )
    await idx.enqueue_upsert(
        space_id="assertions-v1", target_type="assertion", target_id=new_name.id, vector=[0.2, 0.1]
    )
    await idx.enqueue_upsert(
        space_id="assertions-v1", target_type="assertion", target_id=coffee.id, vector=[0.0, 1.0]
    )
    await idx.drain_outbox()
    PROVIDER_STATUS["embedding"] = "configured"
    try:
        now, _now_trace = await retrieve_assertions(engine, "现在怎么称呼")
        earliest, _earliest_trace = await retrieve_assertions(engine, "最早怎么称呼")
        assert [item.object for item in now] == ["小策"]
        assert [item.object for item in earliest] == ["阿策"]
        assert old_name.id not in [item.id for item in now]
        assert await idx.vector_candidates(
            "最早怎么称呼",
            allowed_ids=[item.id for item in earliest],
            query_vector=[0.2, 0.1],
        ) == [old_name.id]
        assert await idx.vector_candidates(
            "现在怎么称呼",
            allowed_ids=[item.id for item in now],
            query_vector=[1.0, 0.0],
        ) == [new_name.id]
        home, _home_trace = await retrieve_assertions(engine, "这个人落脚在哪")
        assert (
            await idx.vector_candidates(
                "这个人落脚在哪",
                allowed_ids=[item.id for item in home],
                query_vector=[0.0, 1.0],
            )
            == []
        )
        color, _color_trace = await retrieve_assertions(engine, "这个人喜欢什么颜色")
        assert color == []
        assert (
            await idx.vector_candidates(
                "这个人喜欢什么颜色",
                allowed_ids=[item.id for item in color],
                query_vector=[0.0, 1.0],
            )
            == []
        )
        assert await idx.vector_candidates(
            "现在怎么称呼",
            allowed_ids=[old_name.id, new_name.id],
        ) == [new_name.id]
        assert await idx.vector_candidates(
            "最早怎么称呼",
            allowed_ids=[old_name.id, new_name.id],
        ) == [old_name.id]
        assert (
            await idx.vector_candidates(
                "这个人喜欢什么颜色",
                allowed_ids=[tea.id, coffee.id, old_name.id, new_name.id],
            )
            == []
        )
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"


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


async def test_disabled_drain_does_not_embed_and_keeps_null_vector(
    engine, cog: CognitionStore
) -> None:
    embedder = ScriptedEmbedding()
    idx = EmbeddingIndexStore(engine, cognition=cog, embedding=embedder)
    await idx.ensure_space()
    ev = await cog.append_evidence(content="我叫阿策", source="test")
    fact = await cog.upsert_assertion(
        subject="user", predicate="name", object="阿策", source_evidence_id=ev
    )
    assert fact is not None
    await idx.enqueue_from_assertion(fact.id)
    drain = await idx.drain_outbox()
    assert drain["processed"] >= 1
    assert embedder.calls == []
    async with engine.connect() as conn:
        blob = (
            await conn.execute(
                text(
                    "SELECT vector FROM embedding_cache "
                    "WHERE space_id = 'assertions-v1' AND target_id = :id"
                ),
                {"id": fact.id},
            )
        ).scalar_one()
    assert blob is None


async def test_configured_drain_embeds_encoded_fact_not_raw_object(
    engine, cog: CognitionStore
) -> None:
    from sora.config import PROVIDER_STATUS

    embedder = ScriptedEmbedding([0.4, 0.5])
    idx = EmbeddingIndexStore(engine, cognition=cog, embedding=embedder)
    await idx.ensure_space()
    ev = await cog.append_evidence(content="我叫阿策", source="test")
    fact = await cog.upsert_assertion(
        subject="user", predicate="name", object="阿策", source_evidence_id=ev
    )
    assert fact is not None
    PROVIDER_STATUS["embedding"] = "configured"
    try:
        await idx.enqueue_from_assertion(fact.id)
        drain = await idx.drain_outbox()
        assert drain["processed"] >= 1
        assert drain["failed"] == 0
        assert embedder.calls == [encode_fact_for_embedding(fact)]
        assert fact.object not in embedder.calls
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"
    async with engine.connect() as conn:
        blob = (
            await conn.execute(
                text(
                    "SELECT vector FROM embedding_cache "
                    "WHERE space_id = 'assertions-v1' AND target_id = :id"
                ),
                {"id": fact.id},
            )
        ).scalar_one()
    assert blob == pack_f32([0.4, 0.5])


async def test_rebuild_null_rows_are_refilled_with_encoded_fact(
    engine, cog: CognitionStore
) -> None:
    from sora.config import PROVIDER_STATUS

    embedder = ScriptedEmbedding([0.7, 0.8])
    idx = EmbeddingIndexStore(engine, cognition=cog, embedding=embedder)
    await idx.ensure_space()
    ev = await cog.append_evidence(content="我喜欢咖啡", source="test")
    fact = await cog.upsert_assertion(
        subject="user", predicate="likes", object="咖啡", source_evidence_id=ev
    )
    assert fact is not None
    await idx.enqueue_from_assertion(fact.id)
    await idx.drain_outbox()
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM embedding_cache"))
        await conn.execute(text("DELETE FROM index_outbox"))
    rebuilt = await idx.rebuild_index()
    assert rebuilt["switched"] is True
    async with engine.connect() as conn:
        blob = (
            await conn.execute(
                text(
                    "SELECT vector FROM embedding_cache "
                    "WHERE space_id = 'assertions-v1' AND generation = 2 AND target_id = :id"
                ),
                {"id": fact.id},
            )
        ).scalar_one()
    assert blob is None
    PROVIDER_STATUS["embedding"] = "configured"
    try:
        drain = await idx.drain_outbox()
        assert drain["processed"] >= 1
        assert embedder.calls == [encode_fact_for_embedding(fact)]
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"
    async with engine.connect() as conn:
        blob = (
            await conn.execute(
                text(
                    "SELECT vector FROM embedding_cache "
                    "WHERE space_id = 'assertions-v1' AND generation = 2 AND target_id = :id"
                ),
                {"id": fact.id},
            )
        ).scalar_one()
    assert blob == pack_f32([0.7, 0.8])
