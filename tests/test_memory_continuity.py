"""SQLite integration coverage for assertion provenance and forgetting continuity."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from sora.cognition.indexing import EmbeddingIndexStore
from sora.cognition.reflection import ReflectionStore
from sora.cognition.store import Assertion, CognitionStore
from sora.store import apply_migrations, create_engine, db, dispose_engine

pytestmark = pytest.mark.asyncio

_TS = "2026-01-01T00:00:00+00:00"
_MIGRATION = "0020_memory_continuity"


@pytest_asyncio.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    engine = await create_engine(tmp_path / "continuity.db")
    try:
        await apply_migrations(engine)
        yield engine
    finally:
        await dispose_engine(engine)


@pytest.fixture
def cog(engine: AsyncEngine) -> CognitionStore:
    return CognitionStore(engine)


async def _remember(
    cog: CognitionStore, predicate: str, value: str, *, evidence: str | None = None
) -> Assertion:
    if evidence is None:
        evidence = await cog.append_evidence(content=f"{predicate}: {value}", source="test")
    assertion = await cog.upsert_assertion(
        subject="user", predicate=predicate, object=value, source_evidence_id=evidence
    )
    assert assertion is not None
    return assertion


async def _seed_context(conn: AsyncConnection, assertion_id: str) -> None:
    await conn.execute(
        text("""
            INSERT INTO working_memory (id, retrieved_json, recent_json, updated_at)
            VALUES (1, :retrieved, :recent, :ts)
        """),
        {"retrieved": json.dumps([{"id": assertion_id}]), "recent": '["private"]', "ts": _TS},
    )
    await conn.execute(
        text("INSERT INTO attention_focus (id, focus_json, updated_at) VALUES (1, :focus, :ts)"),
        {"focus": json.dumps({"assertion": assertion_id}), "ts": _TS},
    )
    await conn.execute(
        text("""
            INSERT INTO confidence_claims
                (claim_id, claim_type, target_ref, probability_band,
                 evidence_quality, decided_action, created_at)
            VALUES ('claim', 'memory', :ref, 'high', 'direct', 'answer', :ts)
        """),
        {"ref": assertion_id, "ts": _TS},
    )


async def _seed_projection_chain(
    conn: AsyncConnection, prefix: str, evidence_id: str
) -> tuple[str, set[str]]:
    episode_id = f"{prefix}-episode"
    await conn.execute(
        text("""
            INSERT INTO episodes (id, title, summary, started_at)
            VALUES (:id, :title, :summary, :ts)
        """),
        {"id": episode_id, "title": prefix, "summary": f"{prefix} summary", "ts": _TS},
    )
    await conn.execute(
        text("INSERT INTO episode_evidence (episode_id, evidence_id) VALUES (:ep, :ev)"),
        {"ep": episode_id, "ev": evidence_id},
    )
    # Import order must not affect propagation through multiple reflection hops.
    reflections = [
        (f"{prefix}-leaf", f"reflection:{prefix}-middle"),
        (f"{prefix}-middle", f"reflection:{prefix}-root"),
        (f"{prefix}-root", f"episode:{episode_id}"),
    ]
    await conn.execute(
        text("""
            INSERT INTO reflections
                (reflection_id, kind, text, evidence_json, confidence, status, created_at)
            VALUES (:id, 'insight', :content, :refs, 0.6, 'active', :ts)
        """),
        [
            {"id": rid, "content": f"{prefix} insight", "refs": json.dumps([ref]), "ts": _TS}
            for rid, ref in reflections
        ],
    )
    return episode_id, {rid for rid, _ in reflections}


@pytest.mark.parametrize(("original", "opposite"), [("likes", "dislikes"), ("dislikes", "likes")])
async def test_multiple_preferences_survive_an_exact_opposite_correction(
    cog: CognitionStore, original: str, opposite: str
) -> None:
    source = await cog.append_evidence(content="Two independent preferences", source="test")
    coffee = await _remember(cog, original, "coffee", evidence=source)
    tea = await _remember(cog, original, "tea", evidence=source)
    noise = await _remember(cog, opposite, "noise")
    assert {a.id for a in await cog.list_active_assertions()} == {coffee.id, tea.id, noise.id}

    corrected = await _remember(cog, opposite, "coffee")
    active = {(a.predicate, a.object): a.id for a in await cog.list_active_assertions()}
    assert active == {
        (opposite, "coffee"): corrected.id,
        (original, "tea"): tea.id,
        (opposite, "noise"): noise.id,
    }
    assert {a.id for a in await cog.search_active("coffee")} == {corrected.id}
    explained = await cog.explain(corrected.id)
    assert explained is not None
    assert [(a["id"], a["status"]) for a in explained["previous_versions"]] == [
        (coffee.id, "superseded")
    ]
    assert {a["id"] for a in await cog.user_model_facts()} == {corrected.id, tea.id, noise.id}


async def test_repeated_independent_sources_explain_one_assertion(cog: CognitionStore) -> None:
    first_source = await cog.append_evidence(
        content="I like coffee", source="chat", conversation_id="chat-1", message_id="message-1"
    )
    second_source = await cog.append_evidence(
        content="Coffee is still my preference",
        source="chat",
        conversation_id="chat-2",
        message_id="message-2",
    )
    first = await _remember(cog, "likes", "coffee", evidence=first_source)
    repeated = await _remember(cog, "likes", "coffee", evidence=second_source)
    replayed = await _remember(cog, "likes", "coffee", evidence=second_source)
    assert first.id == repeated.id == replayed.id
    assert [a.id for a in await cog.list_active_assertions()] == [first.id]
    explained = await cog.explain(first.id)
    assert explained is not None
    assert explained["epistemic_kind"] == "user_statement"
    assert explained["previous_versions"] == []
    assert len(explained["sources"]) == 2
    assert {
        s["id"]: (s["content"], s["conversation_id"], s["message_id"]) for s in explained["sources"]
    } == {
        first_source: ("I like coffee", "chat-1", "message-1"),
        second_source: ("Coffee is still my preference", "chat-2", "message-2"),
    }


@pytest.mark.parametrize(
    ("old_predicate", "old_value", "new_predicate", "new_value"),
    [("name", "Old", "name", "New"), ("likes", "coffee", "dislikes", "coffee")],
)
async def test_superseded_evidence_cannot_replay_even_after_fresh_reaffirmation(
    cog: CognitionStore, old_predicate: str, old_value: str, new_predicate: str, new_value: str
) -> None:
    old = await _remember(cog, old_predicate, old_value)
    corrected = await _remember(cog, new_predicate, new_value)
    assert (
        await cog.upsert_assertion(
            subject="user",
            predicate=old_predicate,
            object=old_value,
            source_evidence_id=old.source_evidence_id,
        )
        is None
    )
    assert [a.id for a in await cog.list_active_assertions()] == [corrected.id]

    reaffirmed = await _remember(cog, old_predicate, old_value)
    assert reaffirmed.id != old.id
    assert (
        await cog.upsert_assertion(
            subject="user",
            predicate=old_predicate,
            object=old_value,
            source_evidence_id=old.source_evidence_id,
        )
        is None
    )
    explained = await cog.explain(reaffirmed.id)
    assert explained is not None
    assert [s["id"] for s in explained["sources"]] == [reaffirmed.source_evidence_id]
    assert [a.id for a in await cog.list_active_assertions()] == [reaffirmed.id]


@pytest.mark.parametrize(
    ("old_predicate", "old_value", "new_predicate", "new_value"),
    [("name", "Old", "name", "New"), ("likes", "coffee", "dislikes", "coffee")],
)
async def test_delayed_encoding_of_older_evidence_cannot_replace_newer_support(
    engine: AsyncEngine,
    cog: CognitionStore,
    old_predicate: str,
    old_value: str,
    new_predicate: str,
    new_value: str,
) -> None:
    old_source = await cog.append_evidence(content="Old statement", source="test")
    new_source = await cog.append_evidence(content="New statement", source="test")
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE evidence_events SET recorded_at = :ts"), {"ts": _TS})
    current = await _remember(cog, new_predicate, new_value, evidence=new_source)
    assert (
        await cog.upsert_assertion(
            subject="user",
            predicate=old_predicate,
            object=old_value,
            source_evidence_id=old_source,
        )
        is None
    )
    assert [a.id for a in await cog.list_active_assertions()] == [current.id]
    explained = await cog.explain(current.id)
    assert explained is not None
    assert [s["id"] for s in explained["sources"]] == [new_source]


async def test_forget_blocks_old_sources_but_new_evidence_relearns_without_erasing_other_likes(
    engine: AsyncEngine,
    cog: CognitionStore,
) -> None:
    coffee = await _remember(cog, "likes", "coffee")
    extra_source = await cog.append_evidence(content="Coffee again", source="test")
    await _remember(cog, "likes", "coffee", evidence=extra_source)
    tea = await _remember(cog, "likes", "tea")

    assert await cog.forget_assertion(coffee.id)
    assert await cog.forget_assertion(coffee.id)
    assert await cog.explain(coffee.id) is None
    assert [a.id for a in await cog.list_active_assertions()] == [tea.id]
    assert await cog.search_active("coffee") == []
    for source in (coffee.source_evidence_id, extra_source):
        assert source is not None
        assert await cog.is_tombstoned("evidence", source)
        for predicate, value in (("likes", "coffee"), ("dislikes", "coffee"), ("likes", "music")):
            assert (
                await cog.upsert_assertion(
                    subject="user",
                    predicate=predicate,
                    object=value,
                    source_evidence_id=source,
                )
                is None
            )
    async with engine.connect() as conn:
        assert (await conn.execute(text("SELECT COUNT(*) FROM evidence_events"))).scalar_one() == 3

    relearned = await _remember(cog, "likes", "coffee")
    assert relearned.id != coffee.id
    assert {a.id for a in await cog.list_active_assertions()} == {tea.id, relearned.id}
    assert [a.id for a in await cog.search_active("coffee")] == [relearned.id]
    explained = await cog.explain(relearned.id)
    assert explained is not None
    assert [s["id"] for s in explained["sources"]] == [relearned.source_evidence_id]
    assert explained["previous_versions"] == []


async def test_shared_source_cascade_invalidates_multihop_projections_and_context(
    engine: AsyncEngine,
    cog: CognitionStore,
) -> None:
    first_source = await cog.append_evidence(content="Coffee and tea", source="test")
    second_source = await cog.append_evidence(content="Tea and music", source="test")
    coffee = await _remember(cog, "likes", "coffee", evidence=first_source)
    tea = await _remember(cog, "likes", "tea", evidence=first_source)
    await _remember(cog, "likes", "tea", evidence=second_source)
    music = await _remember(cog, "likes", "music", evidence=second_source)
    running = await _remember(cog, "likes", "running")
    assert running.source_evidence_id is not None
    reflections = ReflectionStore(engine)
    direct = await reflections.add_reflection(
        kind="insight", text_content="Related preferences", evidence=[f"assertion:{music.id}"]
    )
    from_evidence = await reflections.add_reflection(
        kind="insight", text_content="Direct evidence", evidence=[f"evidence:{first_source}"]
    )
    async with engine.begin() as conn:
        episode, affected_reflections = await _seed_projection_chain(
            conn, "forgotten", second_source
        )
        kept_episode, kept_reflections = await _seed_projection_chain(
            conn, "kept", running.source_evidence_id
        )
        await _seed_context(conn, coffee.id)
        before_revision = (
            await conn.execute(text("SELECT revision FROM memory_context_state WHERE id = 1"))
        ).scalar_one()
    affected_reflections.update([direct["reflection_id"], from_evidence["reflection_id"]])
    assert await cog.search_active("coffee")
    assert await cog.load_working_memory() is not None

    assert await cog.forget_assertion(coffee.id)
    assert [a.id for a in await cog.list_active_assertions()] == [running.id]
    for assertion in (coffee, tea, music):
        assert await cog.explain(assertion.id) is None
        assert await cog.is_tombstoned("assertion", assertion.id)
    for source in (first_source, second_source):
        assert await cog.is_tombstoned("evidence", source)
    assert not await cog.is_tombstoned("evidence", running.source_evidence_id)
    assert {r["reflection_id"] for r in await reflections.list_active()} == kept_reflections
    assert await reflections.maybe_induct_from_assertions() == []
    for rid in affected_reflections:
        assert await cog.is_tombstoned("reflection", rid)
    assert await cog.is_tombstoned("episode", episode)
    assert not await cog.is_tombstoned("episode", kept_episode)
    async with engine.connect() as conn:
        assert dict((await conn.execute(text("SELECT id, status FROM assertions"))).all()) == {
            coffee.id: "deleted",
            tea.id: "deleted",
            music.id: "deleted",
            running.id: "active",
        }
        episodes = (await conn.execute(text("SELECT id, status, summary FROM episodes"))).all()
        assert {tuple(row) for row in episodes} == {
            (episode, "invalidated", ""),
            (kept_episode, "active", "kept summary"),
        }
        assert (
            set(
                (
                    await conn.execute(
                        text("SELECT reflection_id FROM reflections WHERE status = 'invalidated'")
                    )
                ).scalars()
            )
            == affected_reflections
        )
        for table in (
            "working_memory",
            "attention_focus",
            "confidence_claims",
            "memory_retrieval_traces",
        ):
            assert (await conn.execute(text(f"SELECT COUNT(*) FROM {table}"))).scalar_one() == 0
        state = (
            await conn.execute(
                text("SELECT revision, reset_at FROM memory_context_state WHERE id = 1")
            )
        ).one()
        assert state.revision == before_revision + 1
        assert state.reset_at is not None
    for ref in (
        f"evidence:{first_source}",
        f"assertion:{tea.id}",
        f"episode:{episode}",
        "reflection:forgotten-leaf",
    ):
        with pytest.raises(ValueError, match="tombstoned|forgotten"):
            await reflections.add_reflection(
                kind="insight", text_content="Late result", evidence=[ref]
            )


@pytest.mark.parametrize("with_cognition", [True, False])
async def test_forget_erases_embedding_cache_and_all_payloads_and_rejects_late_enqueue(
    engine: AsyncEngine,
    cog: CognitionStore,
    with_cognition: bool,
) -> None:
    index = EmbeddingIndexStore(engine, cognition=cog if with_cognition else None)
    await index.ensure_space(dim=2)
    forgotten = await _remember(cog, "likes", "coffee")
    kept = await _remember(cog, "likes", "tea")
    done = await index.enqueue_upsert(
        space_id="assertions-v1", target_type="assertion", target_id=forgotten.id, vector=[0.1, 0.2]
    )
    await index.enqueue_upsert(
        space_id="assertions-v1", target_type="assertion", target_id=kept.id, vector=[0.3, 0.4]
    )
    assert (await index.drain_outbox())["processed"] == 2
    pending = await index.enqueue_upsert(
        space_id="assertions-v1", target_type="assertion", target_id=forgotten.id, vector=[0.5, 0.6]
    )
    async with engine.connect() as conn:
        assert (await conn.execute(text("SELECT COUNT(*) FROM embedding_cache"))).scalar_one() == 2
        assert (
            await conn.execute(
                text(
                    "SELECT COUNT(*) FROM index_outbox "
                    "WHERE target_id = :id AND payload IS NOT NULL"
                ),
                {"id": forgotten.id},
            )
        ).scalar_one() == 2

    assert await cog.forget_assertion(forgotten.id)
    assert (
        await index.enqueue_upsert(
            space_id="assertions-v1",
            target_type="assertion",
            target_id=forgotten.id,
            vector=[0.9, 0.8],
        )
        == "dropped_tombstone"
    )
    assert await index.drain_outbox() == {"processed": 0, "skipped": 0, "failed": 0}
    async with engine.connect() as conn:
        assert (
            await conn.execute(text("SELECT target_id FROM embedding_cache"))
        ).scalars().all() == [kept.id]
        rows = (
            await conn.execute(
                text("SELECT outbox_id, state, payload FROM index_outbox WHERE target_id = :id"),
                {"id": forgotten.id},
            )
        ).all()
        assert {tuple(row) for row in rows} == {(done, "dropped", None), (pending, "dropped", None)}
    relearned = await _remember(cog, "likes", "coffee")
    assert (
        await index.enqueue_upsert(
            space_id="assertions-v1",
            target_type="assertion",
            target_id=relearned.id,
            vector=[0.7, 0.8],
        )
        != "dropped_tombstone"
    )
    assert (await index.drain_outbox())["processed"] == 1
    assert (await index.stats())["cache_rows"] == 2


@pytest.mark.parametrize(("requested", "expected"), [(1.0, 0.35), (0.2, 0.2)])
async def test_unsourced_proposals_are_capped_and_explicit_support_promotes_them(
    cog: CognitionStore,
    requested: float,
    expected: float,
) -> None:
    proposal = await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="coffee",
        source_evidence_id=None,
        confidence=requested,
    )
    assert proposal is not None
    assert proposal.confidence == pytest.approx(expected)
    explained = await cog.explain(proposal.id)
    assert explained is not None
    assert explained["epistemic_kind"] == "unsourced"
    assert explained["sources"] == []
    supported = await _remember(cog, "likes", "coffee")
    assert supported.id == proposal.id
    assert supported.confidence == 1.0
    explained = await cog.explain(supported.id)
    assert explained is not None
    assert explained["epistemic_kind"] == "user_statement"
    assert [s["id"] for s in explained["sources"]] == [supported.source_evidence_id]


@pytest.mark.parametrize(
    ("predicate", "value", "proposed_predicate", "proposed_value"),
    [("name", "Current", "name", "Other"), ("likes", "coffee", "dislikes", "coffee")],
)
async def test_unsourced_proposals_cannot_replace_sourced_assertions(
    cog: CognitionStore,
    predicate: str,
    value: str,
    proposed_predicate: str,
    proposed_value: str,
) -> None:
    current = await _remember(cog, predicate, value)
    assert (
        await cog.upsert_assertion(
            subject="user",
            predicate=proposed_predicate,
            object=proposed_value,
            source_evidence_id=None,
            confidence=1.0,
        )
        is None
    )
    repeated = await cog.upsert_assertion(
        subject="user",
        predicate=predicate,
        object=value,
        source_evidence_id=None,
        confidence=0.1,
    )
    assert repeated is not None
    assert repeated.id == current.id
    assert repeated.confidence == current.confidence
    assert [a.id for a in await cog.list_active_assertions()] == [current.id]
    explained = await cog.explain(current.id)
    assert explained is not None
    assert [s["id"] for s in explained["sources"]] == [current.source_evidence_id]


@pytest_asyncio.fixture
async def legacy_engine(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[AsyncEngine]:
    engine = await create_engine(tmp_path / "legacy-0019.db")

    async def skip_0020(conn: AsyncConnection) -> None:
        pass

    try:
        with monkeypatch.context() as patch:
            patch.setattr(db, "_apply_0020_memory_continuity", skip_0020)
            assert "0019_care_identity" in await apply_migrations(engine)
        async with engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM schema_migrations WHERE id = :id"), {"id": _MIGRATION}
            )
            assert (
                await conn.execute(
                    text("SELECT COUNT(*) FROM sqlite_master WHERE name = 'assertion_sources'")
                )
            ).scalar_one() == 0
            assert "memory_revision" not in {
                row[1] for row in (await conn.execute(text("PRAGMA table_info(messages)"))).all()
            }
        yield engine
    finally:
        await dispose_engine(engine)


async def _snapshot(engine: AsyncEngine) -> dict[str, list[tuple]]:
    tables = (
        "schema_migrations",
        "assertions",
        "assertion_sources",
        "evidence_events",
        "memory_tombstones",
        "assertion_search",
        "assertion_fts",
        "embedding_cache",
        "index_outbox",
        "episodes",
        "reflections",
        "memory_context_state",
        "messages",
        "interaction_evidence",
    )
    async with engine.connect() as conn:
        return {
            table: [
                tuple(row)
                for row in (await conn.execute(text(f"SELECT * FROM {table} ORDER BY rowid"))).all()
            ]
            for table in tables
        }


async def test_0020_upgrades_seeded_0019_and_is_idempotent(legacy_engine: AsyncEngine) -> None:
    engine = legacy_engine
    async with engine.begin() as conn:
        await conn.execute(
            text("""
                INSERT INTO evidence_events (id, kind, source, content, occurred_at, recorded_at)
                VALUES (:id, 'user_turn', 'legacy', :content, :ts, :ts)
            """),
            [
                {"id": "old-source", "content": "Old name and coffee", "ts": _TS},
                {"id": "kept-source", "content": "Dislikes noise", "ts": _TS},
            ],
        )
        assertions = [
            {"id": "deleted", "p": "name", "o": "Old", "status": "deleted", "ev": "old-source"},
            {"id": "shared", "p": "likes", "o": "coffee", "status": "active", "ev": "old-source"},
            {"id": "kept", "p": "dislikes", "o": "noise", "status": "active", "ev": "kept-source"},
        ]
        await conn.execute(
            text("""
                INSERT INTO assertions
                    (id, subject, predicate, object, confidence, status,
                     source_evidence_id, created_at, updated_at)
                VALUES (:id, 'user', :p, :o, 1.0, :status, :ev, :ts, :ts)
            """),
            [{**a, "ts": _TS} for a in assertions],
        )
        for a in assertions:
            await conn.execute(
                text("""
                INSERT INTO assertion_search (assertion_id, subject, predicate, object)
                VALUES (:id, 'user', :p, :o)
            """),
                a,
            )
            await conn.execute(
                text("""
                INSERT INTO assertion_fts
                    (assertion_id, subject, predicate, object, status, tokenize)
                VALUES (:id, 'user', :p, :o, 'active', 'unicode61')
            """),
                a,
            )
        await conn.execute(
            text("""
                INSERT INTO memory_tombstones (target_type, target_id, reason, created_at)
                VALUES (:kind, :id, 'user_forget', :ts)
            """),
            [
                {"kind": "assertion", "id": "deleted", "ts": _TS},
                {"kind": "assertion_key", "id": "user:name", "ts": _TS},
            ],
        )
        await conn.execute(
            text("""
            INSERT INTO embedding_spaces
                (space_id, model_id, dim, generation, status, created_at)
            VALUES ('assertions-v1', 'none', 1, 1, 'active', :ts)
        """),
            {"ts": _TS},
        )
        for a in assertions:
            await conn.execute(
                text("""
                INSERT INTO embedding_cache
                    (cache_id, space_id, generation, target_type, target_id, vector, updated_at)
                VALUES (:id, 'assertions-v1', 1, 'assertion', :id, :vector, :ts)
            """),
                {"id": a["id"], "vector": b"\x00\x00\x80?", "ts": _TS},
            )
            await conn.execute(
                text("""
                INSERT INTO index_outbox
                    (outbox_id, space_id, generation, op, target_type, target_id,
                     payload, state, created_at, updated_at)
                VALUES (:id, 'assertions-v1', 1, 'upsert', 'assertion', :id,
                        '0000803f', :state, :ts, :ts)
            """),
                {"id": a["id"], "state": "pending" if a["id"] == "shared" else "done", "ts": _TS},
            )
        episode, invalid_reflections = await _seed_projection_chain(conn, "old", "old-source")
        kept_episode, kept_reflections = await _seed_projection_chain(conn, "kept", "kept-source")
        await _seed_context(conn, "deleted")
        await conn.execute(
            text("""
            INSERT INTO messages (id, role, content, created_at)
            VALUES ('legacy-message', 'user', 'Old statement', :ts)
        """),
            {"ts": _TS},
        )
        await conn.execute(
            text("""
            INSERT INTO interaction_evidence
                (id, conversation_id, kind, source, content, created_at)
            VALUES ('legacy-tool', 'chat', 'tool_result', 'local', 'Old result', :ts)
        """),
            {"ts": _TS},
        )

    assert await apply_migrations(engine) == [_MIGRATION]
    cog = CognitionStore(engine)
    assert [a.id for a in await cog.list_active_assertions()] == ["kept"]
    assert await cog.explain("deleted") is None
    assert await cog.explain("shared") is None
    explained = await cog.explain("kept")
    assert explained is not None
    assert [s["id"] for s in explained["sources"]] == ["kept-source"]
    assert {
        r["reflection_id"] for r in await ReflectionStore(engine).list_active()
    } == kept_reflections
    assert await cog.is_tombstoned("episode", episode)
    for rid in invalid_reflections:
        assert await cog.is_tombstoned("reflection", rid)
    assert (
        await cog.upsert_assertion(
            subject="user",
            predicate="likes",
            object="coffee",
            source_evidence_id="old-source",
        )
        is None
    )
    async with engine.connect() as conn:
        assert dict((await conn.execute(text("SELECT id, status FROM assertions"))).all()) == {
            "deleted": "deleted",
            "shared": "deleted",
            "kept": "active",
        }
        assert {
            tuple(r)
            for r in (
                await conn.execute(text("SELECT assertion_id, evidence_id FROM assertion_sources"))
            ).all()
        } == {("deleted", "old-source"), ("shared", "old-source"), ("kept", "kept-source")}
        for table, column in (
            ("assertion_search", "assertion_id"),
            ("assertion_fts", "assertion_id"),
            ("embedding_cache", "target_id"),
        ):
            assert (await conn.execute(text(f"SELECT {column} FROM {table}"))).scalars().all() == [
                "kept"
            ]
        assert {
            tuple(r)
            for r in (
                await conn.execute(text("SELECT target_id, state, payload FROM index_outbox"))
            ).all()
        } == {
            ("deleted", "dropped", None),
            ("shared", "dropped", None),
            ("kept", "done", "0000803f"),
        }
        assert {
            tuple(r)
            for r in (await conn.execute(text("SELECT id, status, summary FROM episodes"))).all()
        } == {(episode, "invalidated", ""), (kept_episode, "active", "kept summary")}
        for table in ("working_memory", "attention_focus", "confidence_claims"):
            assert (await conn.execute(text(f"SELECT COUNT(*) FROM {table}"))).scalar_one() == 0
        state = (
            await conn.execute(
                text("SELECT revision, reset_at FROM memory_context_state WHERE id = 1")
            )
        ).one()
        assert state.revision == 1
        assert state.reset_at is not None
        assert (await conn.execute(text("PRAGMA foreign_key_check"))).all() == []

    # Triggers capture the database revision even when wall-clock timestamps are old.
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE memory_context_state SET revision = 7 WHERE id = 1"))
        await conn.execute(
            text("""
            INSERT INTO messages (id, role, content, created_at, memory_revision)
            VALUES ('new-message', 'user', 'New statement', :ts, -1)
        """),
            {"ts": _TS},
        )
        await conn.execute(
            text("""
            INSERT INTO interaction_evidence
                (id, conversation_id, kind, source, content, created_at, memory_revision)
            VALUES ('new-tool', 'chat', 'tool_result', 'local', 'New result', :ts, -1)
        """),
            {"ts": _TS},
        )
        assert dict(
            (await conn.execute(text("SELECT id, memory_revision FROM messages"))).all()
        ) == {
            "legacy-message": 0,
            "new-message": 7,
        }
        assert dict(
            (await conn.execute(text("SELECT id, memory_revision FROM interaction_evidence"))).all()
        ) == {"legacy-tool": 0, "new-tool": 7}
    before = await _snapshot(engine)
    assert await apply_migrations(engine) == []
    assert await _snapshot(engine) == before


@pytest.mark.parametrize(
    ("nickname", "expected_nickname"), [("Old", None), ("Different", "Different")]
)
async def test_0020_forgets_superseded_support_and_clears_matching_onboarding_nickname(
    legacy_engine: AsyncEngine, nickname: str, expected_nickname: str | None
) -> None:
    engine = legacy_engine
    async with engine.begin() as conn:
        await conn.execute(
            text("""
                INSERT INTO evidence_events (id, kind, source, content, occurred_at, recorded_at)
                VALUES (:id, 'user_turn', 'legacy', :content, :ts, :ts)
            """),
            [
                {"id": "historical-source", "content": "Old name and coffee", "ts": _TS},
                {"id": "current-source", "content": "Old name reaffirmed", "ts": _TS},
                {"id": "unrelated-source", "content": "I like tea", "ts": _TS},
            ],
        )
        await conn.execute(
            text("""
                INSERT INTO assertions
                    (id, subject, predicate, object, confidence, status,
                     source_evidence_id, superseded_by, created_at, updated_at)
                VALUES (:id, 'user', :predicate, :object, 1.0, :status,
                        :source, :next, :ts, :ts)
            """),
            [
                {
                    "id": "historical-name",
                    "predicate": "name",
                    "object": "Old",
                    "status": "superseded",
                    "source": "historical-source",
                    "next": "deleted-name",
                    "ts": _TS,
                },
                {
                    "id": "deleted-name",
                    "predicate": "name",
                    "object": "Old",
                    "status": "deleted",
                    "source": "current-source",
                    "next": None,
                    "ts": _TS,
                },
                {
                    "id": "shared-preference",
                    "predicate": "likes",
                    "object": "coffee",
                    "status": "active",
                    "source": "historical-source",
                    "next": None,
                    "ts": _TS,
                },
                {
                    "id": "unrelated-preference",
                    "predicate": "likes",
                    "object": "tea",
                    "status": "active",
                    "source": "unrelated-source",
                    "next": None,
                    "ts": _TS,
                },
            ],
        )
        await conn.execute(
            text("""
                INSERT INTO memory_tombstones (target_type, target_id, reason, created_at)
                VALUES ('assertion', 'deleted-name', 'user_forget', :ts)
            """),
            {"ts": _TS},
        )
        historical_episode, invalid_reflections = await _seed_projection_chain(
            conn, "historical", "historical-source"
        )
        kept_episode, kept_reflections = await _seed_projection_chain(
            conn, "unrelated", "unrelated-source"
        )
        await conn.execute(
            text("""
                INSERT INTO reflections
                    (reflection_id, kind, text, evidence_json, confidence, status, created_at)
                VALUES ('historical-insight', 'insight', 'Remembered old name',
                        :refs, 0.6, 'active', :ts)
            """),
            {"refs": json.dumps(["assertion:historical-name"]), "ts": _TS},
        )
        invalid_reflections.add("historical-insight")
        await conn.execute(
            text("""
            CREATE TABLE onboarding_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                state TEXT NOT NULL,
                vault_mode TEXT,
                nickname TEXT,
                updated_at TEXT NOT NULL
            )
        """)
        )
        await conn.execute(
            text("""
                INSERT INTO onboarding_state (id, state, vault_mode, nickname, updated_at)
                VALUES (1, 'completed', 'convenience', :nickname, :ts)
            """),
            {"nickname": nickname, "ts": _TS},
        )

    assert await apply_migrations(engine) == [_MIGRATION]
    cog = CognitionStore(engine)
    assert [a.id for a in await cog.list_active_assertions()] == ["unrelated-preference"]
    for assertion_id in ("deleted-name", "historical-name", "shared-preference"):
        assert await cog.is_tombstoned("assertion", assertion_id)
        assert await cog.explain(assertion_id) is None
    for source in ("current-source", "historical-source"):
        assert await cog.is_tombstoned("evidence", source)
        assert (
            await cog.upsert_assertion(
                subject="user",
                predicate="likes",
                object="music",
                source_evidence_id=source,
            )
            is None
        )
    assert not await cog.is_tombstoned("evidence", "unrelated-source")
    assert not await cog.is_tombstoned("assertion", "unrelated-preference")
    explained = await cog.explain("unrelated-preference")
    assert explained is not None
    assert [s["id"] for s in explained["sources"]] == ["unrelated-source"]
    assert await cog.is_tombstoned("episode", historical_episode)
    assert not await cog.is_tombstoned("episode", kept_episode)
    for reflection_id in invalid_reflections:
        assert await cog.is_tombstoned("reflection", reflection_id)
    assert {
        r["reflection_id"] for r in await ReflectionStore(engine).list_active()
    } == kept_reflections
    async with engine.connect() as conn:
        assert dict((await conn.execute(text("SELECT id, status FROM assertions"))).all()) == {
            "historical-name": "deleted",
            "deleted-name": "deleted",
            "shared-preference": "deleted",
            "unrelated-preference": "active",
        }
        assert {
            tuple(row)
            for row in (await conn.execute(text("SELECT id, status, summary FROM episodes"))).all()
        } == {
            (historical_episode, "invalidated", ""),
            (kept_episode, "active", "unrelated summary"),
        }
        assert (
            set(
                (
                    await conn.execute(
                        text("SELECT reflection_id FROM reflections WHERE status = 'invalidated'")
                    )
                ).scalars()
            )
            == invalid_reflections
        )
        onboarding = (
            await conn.execute(
                text("SELECT state, vault_mode, nickname FROM onboarding_state WHERE id = 1")
            )
        ).one()
        assert tuple(onboarding) == ("completed", "convenience", expected_nickname)
        assert set((await conn.execute(text("SELECT id FROM evidence_events"))).scalars()) == {
            "historical-source",
            "current-source",
            "unrelated-source",
        }


async def test_0020_failed_ddl_rolls_back_schema_and_retry_is_idempotent(
    legacy_engine: AsyncEngine,
) -> None:
    engine = legacy_engine
    added_columns = {
        "evidence_events": "message_id",
        "messages": "memory_revision",
        "interaction_evidence": "memory_revision",
        "care_preferences": "memory_revision",
        "relationship_agreements": "memory_revision",
    }
    async with engine.begin() as conn:
        await conn.execute(
            text("""
                INSERT INTO evidence_events (id, kind, source, content, occurred_at, recorded_at)
                VALUES ('source', 'user_turn', 'legacy', 'I like tea', :ts, :ts)
            """),
            {"ts": _TS},
        )
        await conn.execute(
            text("""
                INSERT INTO assertions
                    (id, subject, predicate, object, status, source_evidence_id,
                     created_at, updated_at)
                VALUES ('assertion', 'user', 'likes', 'tea', 'active', 'source', :ts, :ts)
            """),
            {"ts": _TS},
        )
    schema_query = text("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name")
    async with engine.connect() as conn:
        before_schema = (await conn.execute(schema_query)).all()
        before_migrations = (
            await conn.execute(text("SELECT id, applied_at FROM schema_migrations ORDER BY id"))
        ).all()
        for table, column in added_columns.items():
            assert column not in {
                row[1] for row in (await conn.execute(text(f"PRAGMA table_info({table})"))).all()
            }

    injected: list[str] = []

    def fail_traces_creation(_conn, _cursor, statement, _parameters, _context, _executemany):
        if " ".join(statement.upper().split()).startswith("CREATE TABLE MEMORY_RETRIEVAL_TRACES"):
            injected.append(statement)
            raise RuntimeError("injected memory_retrieval_traces failure")

    event.listen(engine.sync_engine, "before_cursor_execute", fail_traces_creation)
    try:
        with pytest.raises(RuntimeError, match="injected memory_retrieval_traces failure"):
            await apply_migrations(engine)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", fail_traces_creation)
    assert len(injected) == 1

    # Check the on-disk schema through a fresh connection, after the failed transaction.
    await engine.dispose()
    async with engine.connect() as conn:
        names = set((await conn.execute(text("SELECT name FROM sqlite_master"))).scalars())
        assert "assertion_sources" not in names
        assert "idx_assertion_sources_evidence" not in names
        assert "memory_retrieval_traces" not in names
        assert "memory_context_state" not in names
        for table, column in added_columns.items():
            assert column not in {
                row[1] for row in (await conn.execute(text(f"PRAGMA table_info({table})"))).all()
            }, f"{table}.{column} survived the failed migration"
        assert (await conn.execute(schema_query)).all() == before_schema
        assert (
            await conn.execute(text("SELECT id, applied_at FROM schema_migrations ORDER BY id"))
        ).all() == before_migrations
        assert (
            await conn.execute(text("SELECT content FROM evidence_events"))
        ).scalars().all() == ["I like tea"]
        assert (await conn.execute(text("SELECT status FROM assertions"))).scalars().all() == [
            "active"
        ]

    assert await apply_migrations(engine) == [_MIGRATION]
    explained = await CognitionStore(engine).explain("assertion")
    assert explained is not None
    assert [s["id"] for s in explained["sources"]] == ["source"]
    async with engine.connect() as conn:
        for table, column in added_columns.items():
            assert column in {
                row[1] for row in (await conn.execute(text(f"PRAGMA table_info({table})"))).all()
            }
        assert (await conn.execute(text("PRAGMA foreign_key_check"))).all() == []
        upgraded_schema = (await conn.execute(schema_query)).all()
    before_retry = await _snapshot(engine)
    assert await apply_migrations(engine) == []
    assert await _snapshot(engine) == before_retry
    async with engine.connect() as conn:
        assert (await conn.execute(schema_query)).all() == upgraded_schema
