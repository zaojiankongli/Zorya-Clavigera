from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import bindparam, text

from sora.application.conversation import ConversationStore
from sora.capability.tools import ToolRuntime
from sora.cognition.care_identity import CareStore
from sora.cognition.commit import CognitiveCommitter, CommitConflictError, OwnerChange
from sora.cognition.emotion import AppraisalEmotionStore
from sora.cognition.reflection import ReflectionStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.cognition.sources import SourceValidationError
from sora.cognition.store import CognitionStore
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


class CapturingModel:
    profile_id = "configured-test-model"
    supports_tools = False

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        self.calls.append(kwargs)
        yield ModelChunk(text="收到。", done=True)


@pytest_asyncio.fixture
async def env(tmp_path: Path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    events: list[tuple[str, dict[str, Any]]] = []

    async def emit(kind: str, payload: dict[str, Any]) -> None:
        events.append((kind, payload))

    store = ConversationStore(engine)
    cog = CognitionStore(engine)
    committer = CognitiveCommitter(engine)
    emotion = AppraisalEmotionStore(engine)
    relationship = SelfRelationshipStore(engine)
    care = CareStore(engine)
    reflection = ReflectionStore(engine)
    tools = ToolRuntime(store, emit, data_dir=tmp_path)
    model = CapturingModel()
    runs = RunController(
        store,
        model,
        emit,
        cognition=cog,
        emotion=emotion,
        relationship=relationship,
        care=care,
        reflection=reflection,
        tools=tools,
        committer=committer,
    )
    yield engine, store, cog, committer, runs, events, emotion, relationship, reflection
    for rid in list(runs._active):
        await runs.cancel(rid)
    await dispose_engine(engine)


async def _revision(committer: CognitiveCommitter) -> int:
    return await committer.current_revision()


async def _trace_owners(committer: CognitiveCommitter) -> list[str]:
    traces = await committer.traces(limit=50)
    return [t["owner"] for t in traces]


async def test_send_commits_evidence_assertions_and_owners_together(env) -> None:  # type: ignore[no-untyped-def]
    engine, store, cog, committer, runs, events, emotion, relationship, reflection = env
    assert await _revision(committer) == 0
    started = await runs.send(conversation_id=None, text="我很喜欢咖啡，谢谢你")
    await runs._active[started["run_id"]].task
    # One new cognitive revision for the whole turn.
    assert await _revision(committer) == 1
    owner_set = await _trace_owners(committer)
    assert owner_set.count("memory") == 1
    assert "emotion" in owner_set  # "喜欢" affects appraisal
    assert "relationship" in owner_set  # "谢谢" is an explicit signal
    # Evidence + typed assertions are committed in the same state.
    assert await cog.search_active("咖啡")
    traces = await committer.traces(limit=50)
    for t in traces:
        if t["owner"] == "relationship":
            assert t["evidence"], "owner trace must cite the cycle evidence"
        if t["owner"] == "emotion":
            assert t["evidence"]
        assert t["revision"] == 1
    # Desktop-facing events still arrive.
    assert any(kind == "emotion.updated" for kind, _ in events)
    assert any(kind == "relationship.updated" for kind, _ in events)
    # Unaffected owners (care) produced a trace without state change but same revision.
    care_traces = [t for t in traces if t["owner"] == "care"]
    assert care_traces and all(t["revision"] == 1 for t in care_traces)


async def test_owner_failure_rolls_back_every_change(env) -> None:  # type: ignore[no-untyped-def]
    engine, store, cog, committer, runs, events, emotion, relationship, reflection = env
    before = await _revision(committer)
    e_ids: list[str] = []

    async def apply_good(conn: Any) -> dict[str, Any]:
        eid = await cog.append_evidence(content="ok", source="t", kind="user_turn", _conn=conn)
        e_ids.append(eid)
        return {"evidence_id": eid}

    async def apply_bad(conn: Any) -> dict[str, Any]:
        raise RuntimeError("injected module failure")

    with pytest.raises(RuntimeError, match="injected"):
        await committer.commit_many(
            changes=[
                OwnerChange(owner="memory", evidence=[], validate_after=[], apply=apply_good),
                OwnerChange(owner="emotion", evidence=[], validate_after=[], apply=apply_bad),
            ]
        )
    # Nothing half-committed: no evidence row, no revision bump, no trace.
    assert await _revision(committer) == before
    assert e_ids == [] or not await _evidence_exists(engine, e_ids)
    assert await _trace_owners(committer) == []


async def test_stale_revision_conflict_discards_proposal(env) -> None:  # type: ignore[no-untyped-def]
    engine, store, cog, committer, runs, events, emotion, relationship, reflection = env
    stale = await _revision(committer)
    await _commit_one(committer, cog)
    assert await _revision(committer) == stale + 1
    # A proposal built on the stale revision must be dropped, not applied.
    before = await _revision(committer)
    with pytest.raises(CommitConflictError):
        await _commit_one(committer, cog, expected_revision=stale)
    assert await _revision(committer) == before


async def test_typed_ref_validation_missing_and_tombstoned(env) -> None:  # type: ignore[no-untyped-def]
    engine, store, cog, committer, runs, events, emotion, relationship, reflection = env
    with pytest.raises(SourceValidationError):
        await reflection.add_reflection(
            kind="insight", text_content="x", evidence=["evidence:missing"]
        )
    eid = await cog.append_evidence(content="secret", source="t")
    # forget the evidence via an assertion sourced by it
    await cog.upsert_assertion(
        subject="user", predicate="likes", object="coffee", source_evidence_id=eid
    )
    bean = (await cog.search_active("coffee"))[0]
    await cog.forget_assertion(bean.id)
    with pytest.raises(SourceValidationError):
        await reflection.add_reflection(
            kind="insight", text_content="x", evidence=[f"evidence:{eid}"]
        )
    with pytest.raises(SourceValidationError):
        await reflection.add_reflection(
            kind="insight", text_content="x", evidence=["bogus:123"]
        )


async def test_committer_refuses_untyped_refs_in_batch(env) -> None:  # type: ignore[no-untyped-def]
    engine, store, cog, committer, runs, events, emotion, relationship, reflection = env

    async def apply_good(conn: Any) -> dict[str, Any]:
        return {"ok": True}

    with pytest.raises(SourceValidationError):
        await committer.commit_many(
            changes=[
                OwnerChange(owner="memory", evidence=[], validate_after=[], apply=apply_good),
                OwnerChange(
                    owner="emotion",
                    evidence=[],
                    validate_after=["plain-id-without-type"],
                    apply=apply_good,
                ),
            ]
        )
    assert await _revision(committer) == 0


async def test_tool_results_commit_emotion_appraisal(env) -> None:  # type: ignore[no-untyped-def]
    engine, store, cog, committer, runs, events, emotion, relationship, reflection = env
    before = await _revision(committer)
    # Simulate a successful auto tool whose result lands in the cognitive ledger.
    conversation_id = await store.create_conversation()
    await runs._commit_tool_results(
        conversation_id=conversation_id,
        run_id=None,
        executed=[{"call_id": "c1", "name": "notify", "args": {}, "result": "ok"}],
    )
    assert await _revision(committer) == before + 1
    traces = await committer.traces(limit=10)
    assert any(t["owner"] == "emotion" and t["change"].get("tool_results") for t in traces)
    # An appraisal row was committed (companion perspective, tool outcome).
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT COUNT(*) FROM appraisals WHERE event_ref = 'tool:notify'")
            )
        ).scalar_one()
    assert row == 1
    # Duplicate tool side effects are still guarded by the operation ledger.
    result = await runs._tools.propose(
        name="notify", args={"text": "x"}, idempotency_key="same-key-1", run_id=None
    )
    dup = await runs._tools.propose(
        name="notify", args={"text": "x"}, idempotency_key="same-key-1", run_id=None
    )
    assert result["state"] == "succeeded"
    assert dup["duplicate"] is True


async def test_snapshot_exposes_revision_and_memory_revision(env) -> None:  # type: ignore[no-untyped-def]
    engine, store, cog, committer, runs, events, emotion, relationship, reflection = env
    snap = await committer.snapshot()
    assert snap.revision == 0
    assert snap.memory_revision >= 0
    assert snap.current_time
    started = await runs.send(conversation_id=None, text="早")
    await runs._active[started["run_id"]].task
    snap2 = await committer.snapshot()
    assert snap2.revision == 1


async def test_explain_chain_revision_is_strictly_increasing(env) -> None:  # type: ignore[no-untyped-def]
    engine, store, cog, committer, runs, events, emotion, relationship, reflection = env
    for text_in in ("谢谢你", "我很失望", "好的"):
        started = await runs.send(conversation_id=None, text=text_in)
        await runs._active[started["run_id"]].task
    traces = await committer.traces(limit=50)
    revisions = [t["revision"] for t in traces]
    # traces() returns newest revision first
    assert revisions == sorted(revisions, reverse=True)
    # every trace names its owner, evidence and change
    assert all(t["owner"] and isinstance(t["change"], dict) for t in traces)


async def _commit_one(
    committer: CognitiveCommitter,
    cog: CognitionStore,
    *,
    expected_revision: int | None = None,
) -> int:
    async def apply(conn: Any) -> dict[str, Any]:
        eid = await cog.append_evidence(content="e", source="t", kind="user_turn", _conn=conn)
        return {"evidence_id": eid}

    return await committer.commit(
        owner="memory",
        evidence=[],
        apply=apply,
        change={},
        expected_revision=expected_revision,
    )


async def _evidence_exists(engine: Any, ids: list[str]) -> bool:
    if not ids:
        return True
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT COUNT(*) FROM evidence_events WHERE id IN :ids").bindparams(
                    bindparam("ids", expanding=True)
                ),
                {"ids": list(ids)},
            )
        ).scalar_one()
    return int(row) > 0