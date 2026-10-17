"""Frozen memory baseline: explicit CRITICAL assertions ride in every turn.

Design: docs/compose/spec/memory-frozen-baseline-20261010.md (H2 of the
Hermes borrowing survey). Retrieval routing decides what is *relevant*;
the baseline read decides what is *always present* -- an explicit boundary
like 「别提工作」 must not vanish exactly when the conversation turns
elsewhere. Invalidation is per-turn re-read: forget/supersede/tombstone
take effect on the next turn with no events to enumerate.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.salience import (
    ImportanceBasis,
    ImportanceLevel,
    ImportanceSignal,
)
from sora.cognition.store import CognitionStore
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def cog(engine: AsyncEngine):
    return CognitionStore(engine)


@pytest_asyncio.fixture
async def store(engine: AsyncEngine):
    from sora.application.conversation import ConversationStore

    cs = ConversationStore(engine)
    await cs.ensure_schema()
    return cs


async def _critical(cog: CognitionStore, predicate: str, obj: str) -> Any:
    ev = await cog.append_evidence(content=f"用户明确说了：{obj}", source="test")
    return await cog.upsert_assertion(
        subject="user",
        predicate=predicate,
        object=obj,
        source_evidence_id=ev,
        confidence=0.9,
        importance=ImportanceSignal(
            level=ImportanceLevel.CRITICAL,
            basis=ImportanceBasis.EXPLICIT_BOUNDARY,
        ),
    )


class _SilentModel:
    profile_id = "offline-v1"
    supports_tools = False

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def stream(self, *, system, history, user_text, tools=None):
        self.calls.append({"system": system})
        yield type("C", (), {"text": "好。", "done": True})()


def _make_runs(
    cog: CognitionStore,
    *,
    profile: str | None = None,
) -> tuple[RunController, _SilentModel]:
    model = _SilentModel()
    runs = RunController(_NullStore(), model, emit=_noop_emit, cognition=cog)
    if profile is not None:
        from sora.runtime.context import (
            DEFAULT_RUNTIME_CONTEXT_BUDGET_PROFILE_REGISTRY,
        )

        runs._context_builder = (
            DEFAULT_RUNTIME_CONTEXT_BUDGET_PROFILE_REGISTRY.get(profile).build()
        )
    return runs, model


async def _noop_emit(_type: str, _payload: dict) -> None:
    return None


class _NullStore:
    """Minimal conversation-store double for prompt-source level tests."""

    def __getattr__(self, name: str) -> Any:
        raise AttributeError(f"unexpected store call in baseline test: {name}")


async def _baseline_item(runs: RunController, user_text: str = "今天天气如何？") -> Any:
    items = await runs._collect_prompt_context_items(user_text)
    return next(
        (i for i in items if i.item_id == "memory.critical_baseline"), None
    )


async def test_boundary_present_under_unrelated_query(cog: CognitionStore) -> None:
    """The core gap this slice closes: relevance routing must not gate boundaries.

    The frame ships from the prompt source; the fact itself rides the
    retrieval merge under assertion:{id}. At this handler level we assert the
    frame appears whenever a CRITICAL assertion exists; the merged fact is
    asserted end-to-end in test_baseline_merged_into_fact_pipeline.
    """
    await _critical(cog, "avoid_topic", "别提工作")
    runs, _ = _make_runs(cog)
    item = await _baseline_item(runs, user_text="今天天气如何？")
    assert item is not None, "baseline frame vanished under an unrelated query"
    assert "长期记忆基线" in item.content
    assert await cog.critical_baseline_assertions()


async def test_forget_removes_baseline_next_turn(cog: CognitionStore) -> None:
    aid = await _critical(cog, "avoid_topic", "别提工作")
    runs, _ = _make_runs(cog)
    assert await _baseline_item(runs) is not None
    assert await cog.forget_assertion(aid.id)
    item = await _baseline_item(runs)
    assert item is None, "forgotten boundary still in the baseline"


async def test_salience_revision_reflected(cog: CognitionStore) -> None:
    """Demoting importance (supersede the salience row) drops it from baseline."""
    ev = await cog.append_evidence(content="咖啡重要", source="test")
    aid = await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="咖啡",
        source_evidence_id=ev,
        confidence=0.8,
        importance=ImportanceSignal(
            level=ImportanceLevel.CRITICAL,
            basis=ImportanceBasis.EXPLICIT_BOUNDARY,
        ),
    )
    # A later evidence row demotes it to plain importance.
    ev2 = await cog.append_evidence(content="咖啡一般重要", source="test")
    await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="咖啡",
        source_evidence_id=ev2,
        confidence=0.8,
        importance=ImportanceSignal(
            level=ImportanceLevel.IMPORTANT,
            basis=ImportanceBasis.EXPLICIT_IMPORTANCE,
        ),
    )
    rows = await cog.critical_baseline_assertions()
    assert all(a.id != aid.id for a in rows), "demoted assertion still CRITICAL in baseline"


async def test_important_level_not_in_baseline(cog: CognitionStore) -> None:
    ev = await cog.append_evidence(content="这个对我挺重要", source="test")
    await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="爬山",
        source_evidence_id=ev,
        confidence=0.7,
        importance=ImportanceSignal(
            level=ImportanceLevel.IMPORTANT,
            basis=ImportanceBasis.EXPLICIT_IMPORTANCE,
        ),
    )
    rows = await cog.critical_baseline_assertions()
    assert rows == [], "IMPORTANT (level=1) leaked into the CRITICAL baseline"


async def test_baseline_fact_survives_stress_budget(store: Any, cog: CognitionStore) -> None:
    """Stress profile end-to-end: the boundary FACT stays; the frame may yield.

    The E6 rule extended (design §2): a decoration never evicts what it
    decorates -- the frame names the baseline layer, the b=1 fact IS the
    baseline. Under a tight budget the frame drops first, exactly like a
    quote shrinks before its fact moves.
    """
    from sora.runtime.context import (
        ContextBudgetProfile,
        ContextBudgetProfileRegistry,
    )

    await _critical(cog, "sensitive_to", "噪音")
    model = _SilentModel()
    runs = RunController(
        store,
        model,
        emit=_noop_emit,
        cognition=cog,
        context_profile_registry=ContextBudgetProfileRegistry.from_profiles(
            (ContextBudgetProfile("stress", 256),)
        ),
        context_profile_id="stress",
    )
    started = await runs.send(conversation_id=None, text="随便聊聊")
    await runs._active[started["run_id"]].task
    system = str(model.calls[-1]["system"])
    fact_lines = [
        line
        for line in system.splitlines()
        if line.startswith("{") and "噪音" in line and "\"b\":1" in line
    ]
    assert fact_lines, (
        "stress budget dropped the boundary fact itself; system: " + system
    )


async def test_cap_eight_latest_first(cog: CognitionStore) -> None:
    # likes is multi-valued: ten distinct objects coexist as parallel rows
    # (a single-valued predicate would fold them into one revision chain).
    for i in range(10):
        ev = await cog.append_evidence(content=f"底线{i}，绝对不能碰", source="test")
        await cog.upsert_assertion(
            subject="user",
            predicate="likes",
            object=f"底线{i}",
            source_evidence_id=ev,
            confidence=0.9,
            importance=ImportanceSignal(
                level=ImportanceLevel.CRITICAL,
                basis=ImportanceBasis.EXPLICIT_BOUNDARY,
            ),
        )
    rows = await cog.critical_baseline_assertions(limit=8)
    assert len(rows) == 8
    # updated_at DESC ordering: the newest boundaries win the cap.
    assert rows[0].object == "底线9"


async def test_baseline_row_reads_revision_not_salience_basis(
    cog: CognitionStore,
) -> None:
    """Column-order regression: `revision` must not read `salience_basis`.

    `critical_baseline_assertions` is the only SELECT in `store.py` that
    returns `salience_basis` *between* `importance_level` and `revision`.
    When the assertion-revision slice appended `a.revision` to the tail of
    every `Assertion(...)` construction site, this one silently read index 10
    -- the basis string 'explicit_boundary' -- as `int(r[10])`, raising
    `ValueError` on every turn that had a CRITICAL assertion. Prompt
    assembly then lost the whole baseline layer, so the symptom surfaced
    three call sites away as "frame line missing".

    Asserting the *parsed value* is what makes this fail here rather than in
    whichever end-to-end test happens to render a prompt first. A row born at
    revision 1 (spec §2.2 site 1) is the cheapest value that cannot be
    confused with a level or a basis.
    """
    await _critical(cog, "avoid_topic", "别提工作")
    rows = await cog.critical_baseline_assertions()
    assert len(rows) == 1
    assert rows[0].revision >= 1, (
        "revision came back at the migration default 0 for a freshly written "
        "assertion -- the read is not picking up a.revision"
    )
    assert rows[0].importance_level == int(ImportanceLevel.CRITICAL)



async def test_no_critical_ships_no_block(cog: CognitionStore) -> None:
    ev = await cog.append_evidence(content="喜欢茶", source="test")
    await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="茶",
        source_evidence_id=ev,
        confidence=0.9,
    )
    assert await cog.critical_baseline_assertions() == []


async def test_baseline_merged_into_fact_pipeline(
    store: Any, cog: CognitionStore
) -> None:
    """End-to-end: the boundary rides the fact pipeline exactly once.

    Single point of presence (design §2, user decision): a CRITICAL assertion
    appears as one assertion:{id} item -- merged into the retrieval pipeline
    when not retrieved, not duplicated when retrieved -- under the baseline
    frame line.
    """
    await _critical(cog, "sensitive_to", "噪音")
    model = _SilentModel()
    runs = RunController(store, model, emit=_noop_emit, cognition=cog)
    started = await runs.send(conversation_id=None, text="今天天气如何？")
    await runs._active[started["run_id"]].task
    system = str(model.calls[-1]["system"])
    assert "长期记忆基线" in system, "frame line missing"
    fact_lines = [
        line for line in system.splitlines() if "噪音" in line and line.startswith("{")
    ]
    assert len(fact_lines) == 1, (
        f"boundary rendered {len(fact_lines)} times, expected exactly 1: {system}"
    )


async def test_retrieved_critical_not_duplicated(
    store: Any, cog: CognitionStore
) -> None:
    """Query hits the boundary AND it is CRITICAL: still one rendering."""
    await _critical(cog, "sensitive_to", "噪音")
    model = _SilentModel()
    runs = RunController(store, model, emit=_noop_emit, cognition=cog)
    started = await runs.send(conversation_id=None, text="我对什么敏感")
    await runs._active[started["run_id"]].task
    system = str(model.calls[-1]["system"])
    fact_lines = [
        line for line in system.splitlines() if "噪音" in line and line.startswith("{")
    ]
    assert len(fact_lines) == 1, (
        f"retrieved CRITICAL fact rendered {len(fact_lines)} times: {system}"
    )
