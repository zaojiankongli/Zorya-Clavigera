"""Live per-fact assertion revisions (0051) -- the 16-point contract.

An assertion ``revision`` is the identity of "what this row says right now".
Every write that changes what the row means -- a restatement, a newly attached
source, a retirement, a delete -- must bump it, and every derived structure that
quotes the row (the embedding cache, the vector lane, the generation rebuild)
must be able to tell a current copy from a stale one.

These tests read the state back out of SQLite rather than trusting a return
value: the revision is a column, and every failure mode pinned here (a cache row
claiming a revision it was not computed from, a rebuild that hardcodes 0, a
shadow swapped in on a row-count match alone) is invisible in a return value and
visible in a SELECT.

``tests/test_temp_root.py`` gates the scratch-root discipline for core/scripts;
the same rule is applied at module entry here, so a machine whose ambient temp
root resolves into the worktree cannot drop a database into the repository.
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.cognition.indexing import EmbeddingIndexStore, pack_f32
from sora.cognition.store import CognitionStore
from sora.config import PROVIDER_STATUS
from sora.scratch import pin_scratch_root
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.db import MIGRATION_IDS

REPO_ROOT = Path(__file__).resolve().parents[1]
PINNED_SCRATCH_ROOT = pin_scratch_root(REPO_ROOT)

SPACE = "assertions-v1"
REVISION_MIGRATION = "0051_assertion_revision"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def cog(engine):
    return CognitionStore(engine)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@contextlib.asynccontextmanager
async def _provider_configured() -> AsyncIterator[None]:
    """Provider status is process-global; every test restores it on the way out."""
    PROVIDER_STATUS["embedding"] = "configured"
    try:
        yield
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"


class _ScriptedEmbedding:
    """Serves one fixed vector. Width 8 matches ``ensure_space``'s default dim.

    The width matters: a probe that reports a different width makes
    ``catch_up``/``rebuild_index`` null every cached vector and re-queue it, which
    would let a "revision is behind" test pass for the unrelated reason that the
    row became a null-vector hole.
    """

    def __init__(self, vector: list[float] | None = None) -> None:
        self.vector = vector or [0.1] * 8
        self.calls: list[str] = []

    async def embed(self, text_value: str) -> list[float]:
        self.calls.append(text_value)
        return list(self.vector)

    async def embed_many(self, texts: list[str]) -> list[list[float]]:
        self.calls.extend(texts)
        return [list(self.vector) for _ in texts]


class _MutatingEmbedding(_ScriptedEmbedding):
    """Mutates the fact slot while the provider call is in flight (contract 10).

    The mutation is hooked onto BOTH ``embed`` and ``embed_many``: the drain may
    reach the provider through either path (batched first, per-fact fallback), and
    a test that only hooks one of them would silently stop mutating -- and start
    passing -- if the implementation changed which it calls.
    """

    def __init__(self, on_embed: Callable[[], Awaitable[None]]) -> None:
        super().__init__()
        self._on_embed = on_embed
        self._mutated = False

    async def _mutate_once(self) -> None:
        # Idempotent: the drain may try the batch path and then fall back to
        # per-fact calls, and a second mutation would be a second revision bump
        # that the assertions below are not about.
        if not self._mutated:
            self._mutated = True
            await self._on_embed()

    async def embed(self, text_value: str) -> list[float]:
        self.calls.append(text_value)
        await self._mutate_once()
        return list(self.vector)

    async def embed_many(self, texts: list[str]) -> list[list[float]]:
        self.calls.extend(texts)
        await self._mutate_once()
        return [list(self.vector) for _ in texts]


async def _revision(engine, assertion_id: str) -> int:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT revision FROM assertions WHERE id = :id"),
                {"id": assertion_id},
            )
        ).first()
    assert row is not None, f"assertion {assertion_id} is gone"
    return int(row[0])


async def _cache_rows(engine, target_id: str) -> list[tuple[int, int, bytes | None]]:
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT generation, source_revision, vector FROM embedding_cache "
                    "WHERE space_id = :sid AND target_type = 'assertion' AND target_id = :id "
                    "ORDER BY generation"
                ),
                {"sid": SPACE, "id": target_id},
            )
        ).all()
    return [(int(row[0]), int(row[1]), row[2]) for row in rows]


async def _cache_row(
    engine, target_id: str, *, generation: int | None = None
) -> tuple[int, int, bytes | None] | None:
    rows = await _cache_rows(engine, target_id)
    if generation is not None:
        return next((row for row in rows if row[0] == generation), None)
    return rows[-1] if rows else None


async def _outbox_row(engine, outbox_id: str) -> tuple[str, int]:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT state, rowid FROM index_outbox WHERE outbox_id = :id"),
                {"id": outbox_id},
            )
        ).first()
    assert row is not None, f"outbox row {outbox_id} vanished"
    return str(row[0]), int(row[1])


async def _pending_outbox(engine) -> int:
    async with engine.connect() as conn:
        count = (
            await conn.execute(
                text(
                    "SELECT COUNT(*) FROM index_outbox "
                    "WHERE space_id = :sid AND state = 'pending'"
                ),
                {"sid": SPACE},
            )
        ).scalar_one()
    return int(count)


async def _done_cursor(engine) -> str:
    """The decimal max rowid of done outbox rows: what ``confirmed_cursor`` must be."""
    async with engine.connect() as conn:
        rowid = (
            await conn.execute(
                text(
                    "SELECT MAX(rowid) FROM index_outbox "
                    "WHERE space_id = :sid AND state = 'done'"
                ),
                {"sid": SPACE},
            )
        ).scalar_one()
    assert rowid is not None, "no done outbox row, so there is no cursor to expect"
    return str(int(rowid))


async def _progress(engine) -> tuple[int, str | None] | None:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT generation, confirmed_cursor FROM index_progress "
                    "WHERE space_id = :sid"
                ),
                {"sid": SPACE},
            )
        ).first()
    if row is None:
        return None
    return int(row[0]), (None if row[1] is None else str(row[1]))


async def _likes(cog: CognitionStore, obj: str, content: str) -> str:
    evidence = await cog.append_evidence(content=content, source="test")
    fact = await cog.upsert_assertion(
        subject="user", predicate="likes", object=obj, source_evidence_id=evidence
    )
    assert fact is not None
    return fact.id


# ---------------------------------------------------------------------------
# The contract
# ---------------------------------------------------------------------------


async def test_01_migration_0051_appends_a_not_null_revision_defaulting_to_0(engine) -> None:
    """Contract 1/16: the migration is the tail, and the column really defaults to 0.

    The default is checked twice on purpose: the pragma states the shape and the
    insert with the column omitted states the behaviour. A migration that appends
    a *nullable* ``revision`` would satisfy neither claim about a fresh database,
    and a pragma-only reading would not notice.
    """
    # Not ``MIGRATION_IDS[-1]``: 0051 is no longer the tail once 0052 lands, and
    # the claim this test actually makes is "0051 was appended and recorded",
    # not "nothing came after it". Pinning the tail made a legitimate later
    # migration look like a regression in 0051 -- and a fixed-size window off
    # the tail has the same defect one slice later. So assert ordering only:
    # 0051 is present, appears exactly once, and sits in the second half of the
    # list (it was appended late in the sequence, not inserted near the front).
    index = MIGRATION_IDS.index(REVISION_MIGRATION)
    assert MIGRATION_IDS.count(REVISION_MIGRATION) == 1
    assert index > len(MIGRATION_IDS) // 2, (
        f"0051 must have been appended late (index {index} of {len(MIGRATION_IDS)})"
    )
    assert REVISION_MIGRATION in MIGRATION_IDS
    async with engine.connect() as conn:
        applied = (await conn.execute(text("SELECT id FROM schema_migrations"))).scalars().all()
        columns = {
            str(row[1]): (str(row[2]), int(row[3]), row[4])
            for row in (await conn.execute(text("PRAGMA table_info(assertions)"))).all()
        }
    assert REVISION_MIGRATION in applied, "the freshly migrated DB did not record 0051"
    assert "revision" in columns, "0051 did not append assertions.revision"
    column_type, not_null, default = columns["revision"]
    assert column_type.upper() == "INTEGER"
    assert not_null == 1
    assert str(default) == "0"

    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO assertions "
                "(id, subject, predicate, object, confidence, status, "
                " source_evidence_id, created_at, updated_at, superseded_by) "
                "VALUES ('pragma-default-row', 'user', 'likes', '灯', 1.0, 'active', "
                " NULL, '2026-10-16T00:00:00+00:00', '2026-10-16T00:00:00+00:00', NULL)"
            )
        )
    assert await _revision(engine, "pragma-default-row") == 0


async def test_02_a_new_assertion_is_born_at_revision_1(engine, cog: CognitionStore) -> None:
    """Contract 2/16: the first stored statement of a fact is revision 1."""
    evidence = await cog.append_evidence(content="我叫阿策", source="test")
    born = await cog.upsert_assertion(
        subject="user", predicate="name", object="阿策", source_evidence_id=evidence
    )
    assert born is not None
    assert born.status == "active"
    assert await _revision(engine, born.id) == 1


async def test_03_restating_the_same_slot_bumps_the_revision(engine, cog: CognitionStore) -> None:
    """Contract 3/16: re-stating the same fact is a new revision of the same row."""
    first_evidence = await cog.append_evidence(content="我喜欢茶", source="test")
    first = await cog.upsert_assertion(
        subject="user", predicate="likes", object="茶", source_evidence_id=first_evidence
    )
    assert first is not None
    assert await _revision(engine, first.id) == 1

    again_evidence = await cog.append_evidence(content="我还是喜欢茶", source="test")
    again = await cog.upsert_assertion(
        subject="user", predicate="likes", object="茶", source_evidence_id=again_evidence
    )
    assert again is not None and again.id == first.id
    assert await _revision(engine, first.id) == 2


async def test_04_attaching_a_source_evidence_bumps_the_revision(
    engine, cog: CognitionStore
) -> None:
    """Contract 4/16: a fact that gains its source is a different statement."""
    unsourced = await cog.upsert_assertion(
        subject="user", predicate="has_pet", object="猫", source_evidence_id=None
    )
    assert unsourced is not None
    assert unsourced.source_evidence_id is None
    assert await _revision(engine, unsourced.id) == 1

    evidence = await cog.append_evidence(content="我养了一只猫", source="test")
    sourced = await cog.upsert_assertion(
        subject="user", predicate="has_pet", object="猫", source_evidence_id=evidence
    )
    assert sourced is not None and sourced.id == unsourced.id
    # The attach really happened; otherwise a bump would be about nothing.
    assert sourced.source_evidence_id == evidence
    assert await _revision(engine, unsourced.id) == 2


async def test_05_a_contradiction_bumps_the_retired_row_and_births_revision_1(
    engine, cog: CognitionStore
) -> None:
    """Contract 5/16: supersede retires one row and starts the replacement at 1."""
    old_evidence = await cog.append_evidence(content="我喜欢咖啡", source="test")
    old = await cog.upsert_assertion(
        subject="user", predicate="likes", object="咖啡", source_evidence_id=old_evidence
    )
    assert old is not None
    assert await _revision(engine, old.id) == 1

    new_evidence = await cog.append_evidence(content="我不喜欢咖啡了", source="test")
    new = await cog.upsert_assertion(
        subject="user", predicate="dislikes", object="咖啡", source_evidence_id=new_evidence
    )
    assert new is not None and new.id != old.id
    assert new.status == "active"
    assert await _revision(engine, new.id) == 1
    assert await _revision(engine, old.id) == 2

    async with engine.connect() as conn:
        retired = (
            await conn.execute(
                text("SELECT status, superseded_by FROM assertions WHERE id = :id"),
                {"id": old.id},
            )
        ).first()
    assert retired is not None
    assert retired[0] == "superseded"
    assert retired[1] == new.id


async def test_06_forget_assertion_bumps_the_deleted_row(
    engine, cog: CognitionStore
) -> None:
    """Contract 6/16: a tombstoned fact moves to a new revision, it does not freeze."""
    evidence = await cog.append_evidence(content="我喜欢烟", source="test")
    fact = await cog.upsert_assertion(
        subject="user", predicate="likes", object="烟", source_evidence_id=evidence
    )
    assert fact is not None
    assert await _revision(engine, fact.id) == 1

    assert await cog.forget_assertion(fact.id) is True
    async with engine.connect() as conn:
        status = (
            await conn.execute(
                text("SELECT status FROM assertions WHERE id = :id"), {"id": fact.id}
            )
        ).scalar_one()
    assert status == "deleted"
    assert await _revision(engine, fact.id) == 2


async def test_07_drain_records_the_assertion_revision_not_the_literal_0(
    engine, cog: CognitionStore
) -> None:
    """Contract 7/16: the cache row names the revision its vector came from.

    Both halves are asserted: the stored ``source_revision`` equals the assertion's
    revision (and is not the old literal 0), and the row really carries the vector
    the provider served -- a revision on a row with no vector would be metadata
    about nothing.
    """
    embedder = _ScriptedEmbedding()
    idx = EmbeddingIndexStore(engine, cognition=cog, embedding=embedder)
    await idx.ensure_space()
    fact_id = await _likes(cog, "茶", "我喜欢茶")
    revision = await _revision(engine, fact_id)

    async with _provider_configured():
        outbox_id = await idx.enqueue_from_assertion(fact_id)
        assert outbox_id and outbox_id != "dropped_tombstone"
        drain = await idx.drain_outbox()

    assert set(drain) == {"processed", "skipped", "failed"}
    assert drain["processed"] >= 1
    cached = await _cache_row(engine, fact_id)
    assert cached is not None
    generation, source_revision, vector = cached
    assert generation == 1
    assert source_revision == revision
    assert source_revision != 0
    assert vector == pack_f32(embedder.vector)
    state, _rowid = await _outbox_row(engine, outbox_id)
    assert state == "done"


async def test_08_a_second_drain_advances_the_cache_rows_source_revision(
    engine, cog: CognitionStore
) -> None:
    """Contract 8/16: the ON CONFLICT DO UPDATE arm carries source_revision.

    The first drain writes the row; the fact then earns revision 2; the second
    drain re-embeds it in place. If the conflict arm updated only the vector, the
    cache row would keep claiming revision 1 while the assertion is at 2 -- which
    is exactly the stale pairing contract 11 has to exclude.
    """
    first_vector = [0.1] * 8
    second_vector = [0.7] * 8
    embedder = _ScriptedEmbedding(first_vector)
    idx = EmbeddingIndexStore(engine, cognition=cog, embedding=embedder)
    await idx.ensure_space()
    fact_id = await _likes(cog, "咖啡", "我喜欢咖啡")

    async with _provider_configured():
        assert await idx.enqueue_from_assertion(fact_id)
        first_drain = await idx.drain_outbox()
    assert first_drain["processed"] >= 1
    first_cached = await _cache_row(engine, fact_id)
    assert first_cached is not None
    assert first_cached[1] == 1
    assert first_cached[2] == pack_f32(first_vector)

    restated = await cog.append_evidence(content="我还是喜欢咖啡", source="test")
    again = await cog.upsert_assertion(
        subject="user", predicate="likes", object="咖啡", source_evidence_id=restated
    )
    assert again is not None and again.id == fact_id
    assert await _revision(engine, fact_id) == 2

    embedder.vector = second_vector
    async with _provider_configured():
        assert await idx.enqueue_from_assertion(fact_id)
        second_drain = await idx.drain_outbox()
    assert second_drain["processed"] >= 1

    cached = await _cache_row(engine, fact_id)
    assert cached is not None
    assert cached[1] == 2
    assert cached[2] == pack_f32(second_vector)


async def test_09_catch_up_requeues_a_row_whose_revision_is_behind(
    engine, cog: CognitionStore
) -> None:
    """Contract 9/16: a behind revision re-queues, not only a NULL vector.

    The precondition is asserted explicitly: the cached vector is NOT NULL and no
    outbox row is pending, so the only thing ``catch_up`` can react to is the
    revision gap. The scripted width is 8 = the recorded dim, so the dim reconcile
    does not null the vector and turn this into the null-hole path.
    """
    first_vector = [0.1] * 8
    second_vector = [0.9] * 8
    embedder = _ScriptedEmbedding(first_vector)
    idx = EmbeddingIndexStore(engine, cognition=cog, embedding=embedder)
    await idx.ensure_space()
    fact_id = await _likes(cog, "咖啡", "我喜欢咖啡")

    async with _provider_configured():
        assert await idx.enqueue_from_assertion(fact_id)
        assert (await idx.drain_outbox())["processed"] >= 1
    cached = await _cache_row(engine, fact_id)
    assert cached is not None and cached[2] is not None
    assert cached[1] == 1
    assert await _pending_outbox(engine) == 0

    restated = await cog.append_evidence(content="我还是喜欢咖啡", source="test")
    again = await cog.upsert_assertion(
        subject="user", predicate="likes", object="咖啡", source_evidence_id=restated
    )
    assert again is not None and again.id == fact_id
    assert await _revision(engine, fact_id) == 2
    # The bump alone queues nothing: catch_up is what has to notice.
    assert await _pending_outbox(engine) == 0

    embedder.vector = second_vector
    async with _provider_configured():
        result = await idx.catch_up()
    assert result is not None
    assert result["processed"] >= 1

    healed = await _cache_row(engine, fact_id)
    assert healed is not None
    assert healed[1] == 2
    assert healed[2] == pack_f32(second_vector)


async def test_10_a_vector_computed_from_a_stale_revision_is_never_stored(
    engine, cog: CognitionStore
) -> None:
    """Contract 10/16: the provider's answer is refused if the fact moved under it.

    The fake provider changes the very slot it is being asked to embed, so the
    vector it returns was computed from revision 1 while the row now says 2.
    Storing that vector under revision 2 would cache a statement the user has
    already replaced. The outbox row must stay pending and be counted in
    ``skipped``, and no cache row may pair the new revision with the old vector.
    """
    holder: dict[str, str] = {}

    async def _mutate_slot() -> None:
        evidence = await cog.append_evidence(content="我改主意了，现在喜欢咖啡", source="test")
        again = await cog.upsert_assertion(
            subject="user", predicate="likes", object="茶", source_evidence_id=evidence
        )
        assert again is not None
        assert again.id == holder["id"]

    embedder = _MutatingEmbedding(_mutate_slot)
    idx = EmbeddingIndexStore(engine, cognition=cog, embedding=embedder)
    await idx.ensure_space()
    fact_id = await _likes(cog, "茶", "我喜欢茶")
    holder["id"] = fact_id
    assert await _revision(engine, fact_id) == 1

    async with _provider_configured():
        outbox_id = await idx.enqueue_from_assertion(fact_id)
        assert outbox_id and outbox_id != "dropped_tombstone"
        drain = await idx.drain_outbox()

    # Non-vacuity: the provider really was asked and really answered a vector.
    assert embedder.calls, "the provider was never called, so this proves nothing"
    # The in-flight change landed, so the vector was genuinely stale.
    assert await _revision(engine, fact_id) == 2
    assert drain["processed"] == 0
    assert drain["skipped"] >= 1
    state, _rowid = await _outbox_row(engine, outbox_id)
    assert state == "pending"
    assert await _cache_row(engine, fact_id) is None
    async with engine.connect() as conn:
        paired = (
            await conn.execute(
                text(
                    "SELECT COUNT(*) FROM embedding_cache c "
                    "JOIN assertions a ON a.id = c.target_id "
                    "WHERE c.target_id = :id AND c.source_revision = a.revision"
                ),
                {"id": fact_id},
            )
        ).scalar_one()
    assert int(paired) == 0


async def test_11_vector_hits_require_a_matching_source_revision(
    engine, cog: CognitionStore
) -> None:
    """Contract 11/16: the vector lane refuses a cache row from another revision.

    The same row is read twice with the same query vector and the same candidate
    window; only its ``source_revision`` changes. Matching is included and traced,
    mismatched is excluded -- so the lane is gated on revision, not on the mere
    presence of a vector.
    """
    idx = EmbeddingIndexStore(engine, cognition=cog)
    space = await idx.ensure_space()
    query_vector = [1.0] + [0.0] * 7
    fact_id = await _likes(cog, "茶", "我喜欢茶")
    assert await _revision(engine, fact_id) == 1

    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO embedding_cache "
                "(cache_id, space_id, generation, target_type, target_id, vector, "
                " source_revision, updated_at) "
                "VALUES ('revision-match', :sid, :gen, 'assertion', :tid, :vec, 1, :ts)"
            ),
            {
                "sid": SPACE,
                "gen": int(space["generation"]),
                "tid": fact_id,
                "vec": pack_f32(query_vector),
                "ts": "2026-10-16T00:00:00+00:00",
            },
        )

    async with _provider_configured():
        matching = await idx.vector_candidate_hits(
            "我喜欢什么", allowed_ids=[fact_id], query_vector=query_vector
        )
    assert [hit.id for hit in matching] == [fact_id]
    trace = matching[0].as_trace()
    assert "source_revision" in trace, f"as_trace lost source_revision: {trace}"
    assert trace["source_revision"] == 1

    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE embedding_cache SET source_revision = 2 WHERE target_id = :id"),
            {"id": fact_id},
        )
    assert await _revision(engine, fact_id) == 1

    async with _provider_configured():
        stale = await idx.vector_candidate_hits(
            "我喜欢什么", allowed_ids=[fact_id], query_vector=query_vector
        )
    assert stale == ()


async def test_12_rebuild_drains_pending_outbox_before_it_swaps(
    engine, cog: CognitionStore
) -> None:
    """Contract 12/16: 追平 -- the shadow copies settled rows, not holes.

    Without the pre-drain the fact would be queued but unembedded, so branch 2
    would place a NULL-vector row into the shadow and the swap would publish an
    index that cannot answer. The settled vector in the shadow row is what proves
    the drain ran first.
    """
    vector = [0.3] * 8
    embedder = _ScriptedEmbedding(vector)
    idx = EmbeddingIndexStore(engine, cognition=cog, embedding=embedder)
    await idx.ensure_space()
    fact_id = await _likes(cog, "茶", "我喜欢茶")

    async with _provider_configured():
        outbox_id = await idx.enqueue_from_assertion(fact_id)
        assert outbox_id and outbox_id != "dropped_tombstone"
        rebuilt = await idx.rebuild_index()

    assert rebuilt["switched"] is True
    drained = rebuilt["drained"]
    assert isinstance(drained, int) and not isinstance(drained, bool), (
        f"drained must be a row count, got {drained!r}"
    )
    assert drained >= 1
    assert {"stale_rows", "drained", "confirmed_cursor"} <= set(rebuilt)
    # Existing keys stay: a caller that only needs the generation must keep working.
    assert {
        "space_id",
        "old_generation",
        "generation",
        "copied_cache_rows",
        "switched",
        "status",
        "model_id",
        "dim",
        "distance",
    } <= set(rebuilt)
    state, _rowid = await _outbox_row(engine, outbox_id)
    assert state == "done"

    shadow = await _cache_rows(engine, fact_id)
    new_generation = int(rebuilt["generation"])
    generations = [row[0] for row in shadow]
    # The drain may settle the row in the generation that is still active, or
    # directly in the shadow; what the contract fixes is that the shadow carries
    # the settled row. Asserting the exact generation list would pin an
    # implementation detail rather than the property.
    assert new_generation in generations
    assert all(generation <= new_generation for generation in generations)
    shadow_row = next(row for row in shadow if row[0] == new_generation)
    generation, source_revision, settled_vector = shadow_row
    assert generation == new_generation
    assert settled_vector == pack_f32(vector)
    assert source_revision == await _revision(engine, fact_id)


async def test_13_shadow_verification_rejects_a_per_row_revision_mismatch(
    engine, cog: CognitionStore
) -> None:
    """Contract 13/16: a row-count match is not a content match.

    Copied here is 1 and expected is 1, so only a per-row revision comparison can
    catch the seeded row. Embedding stays DISABLED for the whole test on purpose:
    the 追平 drain runs at the top of ``rebuild_index``, and with a configured
    provider it would re-queue and heal exactly this stale row, so the mismatch
    would never reach verification and the test would pass while proving nothing.
    """
    idx = EmbeddingIndexStore(engine, cognition=cog)
    space = await idx.ensure_space()
    fact_id = await _likes(cog, "茶", "我喜欢茶")
    revision = await _revision(engine, fact_id)
    assert revision == 1

    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO embedding_cache "
                "(cache_id, space_id, generation, target_type, target_id, vector, "
                " source_revision, updated_at) "
                "VALUES ('stale-revision-seed', :sid, :gen, 'assertion', :tid, :vec, 999, :ts)"
            ),
            {
                "sid": SPACE,
                "gen": int(space["generation"]),
                "tid": fact_id,
                "vec": pack_f32([0.5] * 8),
                "ts": "2026-10-16T00:00:00+00:00",
            },
        )
    seeded = await _cache_row(engine, fact_id, generation=int(space["generation"]))
    assert seeded is not None
    assert seeded[1] == 999
    assert seeded[1] != revision
    assert PROVIDER_STATUS["embedding"] == "disabled"
    assert await _pending_outbox(engine) == 0

    rebuilt = await idx.rebuild_index()

    assert rebuilt["switched"] is False
    assert rebuilt["generation"] == int(space["generation"])
    assert rebuilt["status"] == "active"
    stats = await idx.stats()
    assert stats["generation"] == int(space["generation"])
    assert stats["status"] == "active"
    async with engine.connect() as conn:
        shadow = (
            await conn.execute(
                text(
                    "SELECT COUNT(*) FROM embedding_cache "
                    "WHERE space_id = :sid AND generation = :gen"
                ),
                {"sid": SPACE, "gen": int(space["generation"]) + 1},
            )
        ).scalar_one()
    assert int(shadow) == 0, "the rejected shadow generation was not deleted"
    # The old generation is untouched, stale revision included.
    kept = await _cache_row(engine, fact_id, generation=int(space["generation"]))
    assert kept is not None
    assert kept[1] == 999


async def test_14_rebuild_branch_2_rows_carry_the_real_revision(
    engine, cog: CognitionStore
) -> None:
    """Contract 14/16: a fact with no old cache row is not stamped revision 0.

    Branch 2 exists for active facts the previous generation never cached. Its
    rows are placeholders with a NULL vector, and the revision on them must still
    name the statement they stand for; a literal 0 would read as "older than any
    revision" and be excluded by the vector lane forever. Embedding is disabled so
    nothing drains or heals these placeholders during the rebuild.
    """
    idx = EmbeddingIndexStore(engine, cognition=cog)
    await idx.ensure_space()
    fact_id = await _likes(cog, "咖啡", "我喜欢咖啡")
    revision = await _revision(engine, fact_id)
    assert revision >= 1
    assert await _cache_row(engine, fact_id) is None
    assert await _pending_outbox(engine) == 0
    assert PROVIDER_STATUS["embedding"] == "disabled"

    rebuilt = await idx.rebuild_index()

    assert rebuilt["switched"] is True
    new_generation = int(rebuilt["generation"])
    rows = await _cache_rows(engine, fact_id)
    assert [row[0] for row in rows] == [new_generation]
    generation, source_revision, vector = rows[0]
    assert generation == new_generation
    assert vector is None
    assert source_revision == revision
    assert source_revision != 0


async def test_15_confirmed_cursor_advances_and_stats_expose_it(
    engine, cog: CognitionStore
) -> None:
    """Contract 15/16: the cursor is the decimal max done rowid, and it moves.

    Two drains with one new outbox row between them: the cursor must equal the
    max done rowid each time and strictly advance, which is the property
    ``CAST(confirmed_cursor AS INTEGER)`` is used for. ``stats()`` surfaces both
    the cursor and the generation it was confirmed at.
    """
    embedder = _ScriptedEmbedding([0.2] * 8)
    idx = EmbeddingIndexStore(engine, cognition=cog, embedding=embedder)
    await idx.ensure_space()
    first_fact = await _likes(cog, "茶", "我喜欢茶")

    async with _provider_configured():
        assert await idx.enqueue_from_assertion(first_fact)
        assert (await idx.drain_outbox())["processed"] >= 1
    first = await _progress(engine)
    assert first is not None
    first_generation, cursor_1 = first
    assert cursor_1 is not None
    assert cursor_1.isdigit(), "the cursor is not decimal text"
    assert cursor_1 == await _done_cursor(engine)
    stats_1 = await idx.stats()
    assert str(stats_1["confirmed_cursor"]) == cursor_1
    assert int(stats_1["confirmed_generation"]) == first_generation
    assert int(stats_1["confirmed_generation"]) == int(stats_1["generation"])

    second_fact = await _likes(cog, "咖啡", "我喜欢咖啡")
    async with _provider_configured():
        assert await idx.enqueue_from_assertion(second_fact)
        assert (await idx.drain_outbox())["processed"] >= 1
    second = await _progress(engine)
    assert second is not None
    second_generation, cursor_2 = second
    assert cursor_2 is not None
    assert cursor_2.isdigit()
    assert cursor_2 == await _done_cursor(engine)
    assert int(cursor_2) > int(cursor_1)
    stats_2 = await idx.stats()
    assert str(stats_2["confirmed_cursor"]) == cursor_2
    assert int(stats_2["confirmed_generation"]) == second_generation
    assert int(stats_2["confirmed_generation"]) == int(stats_2["generation"])


async def test_16_rebuild_records_the_cursor_at_the_new_generation(
    engine, cog: CognitionStore
) -> None:
    """Contract 16/16: the confirmed cursor names the generation that produced it.

    A cursor left on the old generation would certify the shadow with a position
    read from the index it replaced. The return value, the table and ``stats()``
    must all agree on the new generation and the same cursor.
    """
    embedder = _ScriptedEmbedding([0.4] * 8)
    idx = EmbeddingIndexStore(engine, cognition=cog, embedding=embedder)
    await idx.ensure_space()
    fact_id = await _likes(cog, "茶", "我喜欢茶")

    async with _provider_configured():
        assert await idx.enqueue_from_assertion(fact_id)
        rebuilt = await idx.rebuild_index()

    assert rebuilt["switched"] is True
    new_generation = int(rebuilt["generation"])
    assert new_generation == 2
    progress = await _progress(engine)
    assert progress is not None
    generation, cursor = progress
    assert cursor is not None
    assert generation == new_generation
    assert cursor == await _done_cursor(engine)
    assert str(rebuilt["confirmed_cursor"]) == cursor
    stats = await idx.stats()
    assert int(stats["confirmed_generation"]) == new_generation
    assert int(stats["generation"]) == new_generation
    assert str(stats["confirmed_cursor"]) == cursor
