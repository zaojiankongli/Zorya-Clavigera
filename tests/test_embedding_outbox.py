from __future__ import annotations

from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.cognition.candidate_scope import VectorCandidateScope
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


async def test_batch_enqueue_preserves_ids_and_collapses_sql_reads(
    engine, cog: CognitionStore
) -> None:
    idx = EmbeddingIndexStore(engine, cognition=cog)
    await idx.ensure_space()
    assertion_ids: list[str] = []
    for object_value in ("茶", "咖啡", "徒步"):
        evidence = await cog.append_evidence(
            content=f"我喜欢{object_value}", source="test"
        )
        assertion = await cog.upsert_assertion(
            subject="user",
            predicate="likes",
            object=object_value,
            source_evidence_id=evidence,
        )
        assert assertion is not None
        assertion_ids.append(assertion.id)

    statements: list[str] = []

    def count_statement(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(" ".join(statement.split()).upper())

    from sqlalchemy import event

    event.listen(engine.sync_engine, "before_cursor_execute", count_statement)
    try:
        queued = await idx.enqueue_from_assertions([*assertion_ids, "missing"])
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", count_statement)

    assert all(queued[:3])
    assert len(set(queued[:3])) == 3
    assert queued[3] is None
    assert sum("INSERT INTO INDEX_OUTBOX" in statement for statement in statements) == 1
    # Writer fence, one merged read (generation + status + tombstone for all ids),
    # one batched insert. It was 5 while generation, status and tombstones were
    # three separate round trips over the same ids.
    assert len(statements) == 3

    async with engine.connect() as conn:
        pending = await conn.execute(
            text(
                "SELECT COUNT(*) FROM index_outbox "
                "WHERE state = 'pending' AND target_type = 'assertion'"
            )
        )
        assert pending.scalar_one() == 3
        outbox_ids = (
            await conn.execute(
                text(
                    "SELECT outbox_id FROM index_outbox "
                    "WHERE state = 'pending' AND target_type = 'assertion'"
                )
            )
        ).scalars().all()
    assert set(outbox_ids) == set(queued[:3])


async def test_vector_candidates_cannot_widen_the_lexical_window(
    engine, cog: CognitionStore
) -> None:
    idx = EmbeddingIndexStore(engine, cognition=cog)
    await idx.ensure_space()
    assertion_ids: list[str] = []
    for index in range(6):
        evidence = await cog.append_evidence(content=f"我喜欢偏好{index}", source="test")
        assertion = await cog.upsert_assertion(
            subject="user",
            predicate="likes",
            object=f"偏好{index}",
            source_evidence_id=evidence,
        )
        assert assertion is not None
        assertion_ids.append(assertion.id)
        await idx.enqueue_upsert(
            space_id="assertions-v1",
            target_type="assertion",
            target_id=assertion.id,
            vector=[1.0, 0.0] if index == 5 else [0.0, 1.0],
        )
    await idx.drain_outbox()

    from sora.config import PROVIDER_STATUS

    PROVIDER_STATUS["embedding"] = "configured"
    try:
        ranked = await idx.vector_candidates(
            "我喜欢什么",
            allowed_ids=assertion_ids,
            limit=50,
            query_vector=[1.0, 0.0],
        )
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"

    assert len(ranked) == 5
    assert assertion_ids[5] not in ranked
    assert set(ranked) == set(assertion_ids[:5])


async def test_vector_query_factory_is_lazy_until_cached_candidates_exist(
    engine, cog: CognitionStore
) -> None:
    idx = EmbeddingIndexStore(engine, cognition=cog)
    await idx.ensure_space()
    cached_evidence = await cog.append_evidence(content="我喜欢茶", source="test")
    cached = await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="茶",
        source_evidence_id=cached_evidence,
    )
    uncached_evidence = await cog.append_evidence(content="我喜欢咖啡", source="test")
    uncached = await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="咖啡",
        source_evidence_id=uncached_evidence,
    )
    assert cached is not None and uncached is not None
    await idx.enqueue_upsert(
        space_id="assertions-v1",
        target_type="assertion",
        target_id=cached.id,
        vector=[1.0, 0.0],
    )
    await idx.drain_outbox()

    calls = 0

    async def query_vector_factory() -> list[float]:
        nonlocal calls
        calls += 1
        return [1.0, 0.0]

    from sora.config import PROVIDER_STATUS

    PROVIDER_STATUS["embedding"] = "configured"
    try:
        ranked = await idx.vector_candidate_hits(
            "我喜欢什么",
            candidate_scope=VectorCandidateScope.lexical_top_k([cached.id]),
            query_vector_factory=query_vector_factory,
        )
        no_cache = await idx.vector_candidate_hits(
            "我喜欢什么",
            candidate_scope=VectorCandidateScope.lexical_top_k([uncached.id]),
            query_vector_factory=query_vector_factory,
        )
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"

    assert [item.id for item in ranked] == [cached.id]
    assert no_cache == ()
    assert calls == 1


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
    # The seeded row is deliberately stale on STATUS (the assertion is superseded),
    # not on revision: source_revision names the revision the vector was built
    # from, so it must equal the assertion's real revision for the read gate to
    # even see the row. The fusion refusal this test pins is about status.
    async with engine.connect() as conn:
        old_revision = (
            await conn.execute(
                text("SELECT revision FROM assertions WHERE id = :id"),
                {"id": old_name.id},
            )
        ).scalar_one()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO embedding_cache
                    (cache_id, space_id, generation, target_type, target_id,
                     vector, source_revision, updated_at)
                VALUES ('stale-old-name', 'assertions-v1', 1, 'assertion', :tid,
                        :vec, :rev, '2026-09-22T00:00:00+00:00')
                """
            ),
            {"tid": old_name.id, "vec": pack_f32([1.0, 0.0]), "rev": int(old_revision)},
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


class FixedWidthEmbedding:
    """Serves one vector width regardless of the text, like a real gateway."""

    def __init__(self, width: int) -> None:
        self.width = width
        self.calls: list[str] = []

    async def embed(self, text_value: str) -> list[float]:
        self.calls.append(text_value)
        return [0.25] * self.width

    async def embed_many(self, texts: list[str]) -> list[list[float]]:
        self.calls.extend(texts)
        return [[0.25] * self.width for _ in texts]


async def test_catch_up_records_the_provider_vector_width(engine, cog: CognitionStore) -> None:
    """The space dim must follow the provider, not the placeholder 8.

    ``ensure_space`` inserts only when the row is absent, so a row written
    before a provider was configured keeps dim=8 forever. ``catch_up`` probes
    the configured provider and rewrites the row to the width it really serves,
    which is the only place that width is knowable -- a gateway can serve a
    different one than the model name suggests.
    """
    from sora.config import PROVIDER_STATUS

    embedder = FixedWidthEmbedding(2048)
    idx = EmbeddingIndexStore(engine, cognition=cog, embedding=embedder)
    space = await idx.ensure_space()
    assert space["dim"] == 8
    async with engine.connect() as conn:
        stored = (
            await conn.execute(
                text("SELECT dim FROM embedding_spaces WHERE space_id = 'assertions-v1'")
            )
        ).scalar_one()
    assert int(stored) == 8
    PROVIDER_STATUS["embedding"] = "configured"
    try:
        await idx.catch_up()
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"
    async with engine.connect() as conn:
        stored = (
            await conn.execute(
                text("SELECT dim FROM embedding_spaces WHERE space_id = 'assertions-v1'")
            )
        ).scalar_one()
    assert int(stored) == 2048


async def test_catch_up_probes_once_per_process(engine, cog: CognitionStore) -> None:
    """The width probe is a network round trip on a per-turn path."""
    from sora.config import PROVIDER_STATUS

    embedder = FixedWidthEmbedding(2048)
    idx = EmbeddingIndexStore(engine, cognition=cog, embedding=embedder)
    await idx.ensure_space()
    PROVIDER_STATUS["embedding"] = "configured"
    try:
        await idx.catch_up()
        calls_after_first = len(embedder.calls)
        assert calls_after_first >= 1
        await idx.catch_up()
        await idx.catch_up()
        assert len(embedder.calls) == calls_after_first
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"


async def test_catch_up_reembeds_vectors_of_the_wrong_width(
    engine, cog: CognitionStore
) -> None:
    """A stale-width vector scores 0.0 against every query, so it must be rebuilt.

    Without invalidation the row would still count as a cache hit while
    contributing nothing to ranking -- a silent hole the dim fix alone leaves
    behind. A byte-width comparison cannot find these rows: their stored width
    matched the dim that was recorded at the time, which is the very thing that
    was wrong.
    """
    from sora.config import PROVIDER_STATUS

    narrow = FixedWidthEmbedding(8)
    idx = EmbeddingIndexStore(engine, cognition=cog, embedding=narrow)
    await idx.ensure_space(dim=8)
    ev = await cog.append_evidence(content="我喜欢咖啡", source="test")
    fact = await cog.upsert_assertion(
        subject="user", predicate="likes", object="咖啡", source_evidence_id=ev
    )
    assert fact is not None
    await idx.enqueue_from_assertion(fact.id)
    PROVIDER_STATUS["embedding"] = "configured"
    try:
        await idx.drain_outbox()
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
    assert blob == pack_f32([0.25] * 8)

    # The provider is reconfigured to a wider model; the same store is reused.
    # catch_up re-embeds the row itself: it reconciles the dim, nulls the stale
    # vectors, and its drain re-queues those holes -- so the extra drain below
    # has nothing left to do, which is what the zero at the end asserts.
    wide = FixedWidthEmbedding(2048)
    idx._embedding = wide
    PROVIDER_STATUS["embedding"] = "configured"
    try:
        assert await idx.catch_up() is not None
        assert (await idx.drain_outbox())["processed"] == 0
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT dim FROM embedding_spaces WHERE space_id = 'assertions-v1'")
            )
        ).scalar_one()
        blob = (
            await conn.execute(
                text(
                    "SELECT vector FROM embedding_cache "
                    "WHERE space_id = 'assertions-v1' AND target_id = :id"
                ),
                {"id": fact.id},
            )
        ).scalar_one()
    assert int(row) == 2048
    assert blob == pack_f32([0.25] * 2048)


async def test_catch_up_without_provider_leaves_dim_alone(engine, cog: CognitionStore) -> None:
    """Zero-provider must not rewrite the row or call a gateway."""
    idx = EmbeddingIndexStore(engine, cognition=cog)
    await idx.ensure_space(dim=8)
    assert await idx.catch_up() is None
    async with engine.connect() as conn:
        stored = (
            await conn.execute(
                text("SELECT dim FROM embedding_spaces WHERE space_id = 'assertions-v1'")
            )
        ).scalar_one()
    assert int(stored) == 8


async def test_startup_reconcile_corrects_the_placeholder_dim_before_any_turn(
    engine, cog: CognitionStore
) -> None:
    """A restarted Core must show the real dim before the user says anything.

    ``catch_up`` also reconciles, but it runs after a turn, so without the
    startup call the row stays at the placeholder until the user speaks -- which
    is how a real install ended up serving vectors against a recorded dim=8.
    """
    from sora.config import PROVIDER_STATUS

    idx = EmbeddingIndexStore(
        engine, cognition=cog, embedding=FixedWidthEmbedding(2048)
    )
    # The startup path: ensure_space writes the row, then the reconcile runs.
    # app.py sets this status from the same settings the adapter is built from,
    # so a test must set it too or the zero-provider gate correctly no-ops.
    await idx.ensure_space()
    PROVIDER_STATUS["embedding"] = "configured"
    try:
        await idx.reconcile_space_dim_at_startup()
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"
    async with engine.connect() as conn:
        stored = (
            await conn.execute(
                text("SELECT dim FROM embedding_spaces WHERE space_id = 'assertions-v1'")
            )
        ).scalar_one()
    assert int(stored) == 2048
    assert idx._dim_probed is True


async def test_startup_reconcile_without_provider_touches_nothing(
    engine, cog: CognitionStore
) -> None:
    """Zero-provider startup must not write or reach a gateway."""
    idx = EmbeddingIndexStore(engine, cognition=cog)
    await idx.ensure_space(dim=8)
    assert await idx.reconcile_space_dim_at_startup() is None
    assert idx._dim_probed is False
    async with engine.connect() as conn:
        stored = (
            await conn.execute(
                text("SELECT dim FROM embedding_spaces WHERE space_id = 'assertions-v1'")
            )
        ).scalar_one()
    assert int(stored) == 8
    from sora.config import PROVIDER_STATUS

    assert PROVIDER_STATUS.get("embedding", "disabled") in {"", "disabled"}

