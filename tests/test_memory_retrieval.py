from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from sora.cognition.encoding import extract_user_assertions
from sora.cognition.prefetch import NEUTRAL_PREFETCH_POLICY
from sora.cognition.ranking import (
    DEFAULT_RANKING_SIGNALS,
    RankingSignalRegistry,
    fuse_ranked_assertions,
)
from sora.cognition.retrieval import (
    PREDICATE_PROTOTYPES,
    VECTOR_ABSTAIN_MIN_COSINE,
    PredicatePrototype,
    _retrieve_assertions_with_prefetch_policy,
    align_prototype_with_query,
    encode_fact_for_embedding,
    encode_query_for_embedding,
    facts_for_query,
    match_query_prototype,
    match_query_prototype_diagnostic,
    nearest_or_abstain,
    query_needs_semantic_rewrite,
    retrieve_assertions,
)
from sora.cognition.salience import (
    ImportanceBasis,
    ImportanceLevel,
    ImportanceSignal,
    importance_signal_from_fields,
)
from sora.cognition.store import Assertion, CognitionStore, preprocess_chinese
from sora.store import apply_migrations, create_engine, dispose_engine

pytestmark = pytest.mark.asyncio




async def test_a_corrected_preference_is_what_search_answers_with(cog: CognitionStore) -> None:
    """规格 §7：纠正偏好后过几天再问，采用新偏好，能区分过去和现在。"""

    old_evidence = await cog.append_evidence(content="我喜欢咖啡", source="test")
    old = await cog.upsert_assertion(
        subject="user", predicate="likes", object="咖啡", source_evidence_id=old_evidence
    )
    assert old is not None

    new_evidence = await cog.append_evidence(content="我不喜欢咖啡了", source="test")
    new = await cog.upsert_assertion(
        subject="user", predicate="dislikes", object="咖啡", source_evidence_id=new_evidence
    )
    assert new is not None and new.id != old.id

    hits = await cog.search_active("咖啡")
    ids = {hit.id for hit in hits}
    assert new.id in ids, "被纠正后的新说法应当搜得到"
    assert old.id not in ids, "被纠正的旧说法仍然作为当前事实被检索到"


async def test_predicate_prototype_requires_explicit_recorded_or_abstain_contract() -> None:
    with pytest.raises(ValueError, match="recorded prototype must map a predicate"):
        PredicatePrototype("missing-lane", "未知问题", None)
    with pytest.raises(ValueError, match="no embedding label"):
        PredicatePrototype("missing-label", "新字段是什么", "new_predicate")


async def test_prototype_diagnostic_preserves_score_and_margin_without_changing_match() -> None:
    match = match_query_prototype_diagnostic(
        [1.0, 0.0],
        {"likes-now": [1.0, 0.0], "dislikes-now": [0.0, 1.0]},
        query="喜欢什么",
        margin=0.0,
    )

    assert match is not None
    assert match.prototype.id == "likes-now"
    assert match.score == pytest.approx(1.0)
    assert match.margin == pytest.approx(1.0)
    assert match.candidate_count == 2
    assert (
        match_query_prototype(
            [1.0, 0.0],
            {"likes-now": [1.0, 0.0], "dislikes-now": [0.0, 1.0]},
            query="喜欢什么",
            margin=0.0,
        )
        is match.prototype
    )


async def test_unique_grammar_focus_can_accept_a_weak_provider_score() -> None:
    match = match_query_prototype(
        [0.0, 1.0],
        {"dislikes-now": [1.0, 0.0]},
        query="吃辣吗",
    )

    assert match is not None and match.id == "dislikes-now"


@pytest_asyncio.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    engine = await create_engine(tmp_path / "retrieval.db")
    await apply_migrations(engine)
    try:
        yield engine
    finally:
        await dispose_engine(engine)


@pytest_asyncio.fixture
async def cog(engine: AsyncEngine) -> CognitionStore:
    return CognitionStore(engine)


async def _remember(
    cog: CognitionStore,
    predicate: str,
    value: str,
    *,
    subject: str = "user",
    occurred_at: str | None = None,
) -> Assertion:
    evidence = await cog.append_evidence(
        content=f"{subject}:{predicate}={value}", source="test", occurred_at=occurred_at
    )
    assertion = await cog.upsert_assertion(
        subject=subject, predicate=predicate, object=value, source_evidence_id=evidence
    )
    assert assertion is not None
    return assertion


async def _set_occurred_at(engine: AsyncEngine, evidence_id: str, occurred_at: str) -> None:
    """Move an evidence event in time; ``event_time_order`` is read from this column."""

    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE evidence_events SET occurred_at = :occ WHERE id = :eid"),
            {"occ": occurred_at, "eid": evidence_id},
        )


async def _selected(engine: AsyncEngine, query: str, **kwargs) -> list:
    """Selected assertions for a query; the trace id is not under test here."""
    selected, _trace_id = await retrieve_assertions(engine, query, **kwargs)
    return selected


async def _trace_by_id(engine: AsyncEngine, trace_id: str | None) -> dict:
    assert trace_id is not None
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT candidates_json, selected_json "
                    "FROM memory_retrieval_traces WHERE id = :id"
                ),
                {"id": trace_id},
            )
        ).mappings().one()
    return {
        "candidates": json.loads(row["candidates_json"]),
        "selected": json.loads(row["selected_json"]),
    }


async def _last_trace(engine: AsyncEngine) -> dict:
    async with engine.connect() as conn:
        row = (
            (
                await conn.execute(
                    text("SELECT * FROM memory_retrieval_traces ORDER BY rowid DESC LIMIT 1")
                )
            )
            .mappings()
            .one()
        )
    return {
        **dict(row),
        "candidates": json.loads(row["candidates_json"]),
        "selected": json.loads(row["selected_json"]),
    }


async def test_explicit_importance_breaks_relevance_ties_without_changing_confidence(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    coffee_evidence = await cog.append_evidence(
        content="我喜欢咖啡，这对我的日常很重要。", source="test"
    )
    coffee = await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="咖啡",
        source_evidence_id=coffee_evidence,
        confidence=0.65,
        importance=ImportanceSignal(
            level=ImportanceLevel.IMPORTANT,
            basis=ImportanceBasis.EXPLICIT_IMPORTANCE,
        ),
    )
    tea = await _remember(cog, "likes", "茶")
    assert coffee is not None
    assert tea.confidence > coffee.confidence

    selected = await cog.search_active("我喜欢什么", limit=1)
    trace = await _last_trace(engine)
    coffee_trace = next(item for item in trace["candidates"] if item["id"] == coffee.id)
    tea_trace = next(item for item in trace["candidates"] if item["id"] == tea.id)

    assert [item.id for item in selected] == [coffee.id]
    assert selected[0].confidence == pytest.approx(0.65)
    assert selected[0].importance_level == ImportanceLevel.IMPORTANT
    assert coffee_trace["salience"] == {
        "present": True,
        "level": 1,
        "basis": "explicit_importance",
        "status": "active",
    }
    assert tea_trace["salience"] == {
        "present": False,
        "level": 0,
        "basis": None,
        "status": None,
    }
    assert coffee_trace["scores"]["user_predicate"] == 100.0
    assert coffee_trace["rank_signals"]["explicit_importance"] == 1.0
    coffee_stages = coffee_trace["stage_ranks"]
    tea_stages = tea_trace["stage_ranks"]
    assert coffee_stages["routes"]["user_predicate"] < tea_stages["routes"]["user_predicate"]
    assert coffee_stages["baseline"] > tea_stages["baseline"]
    assert coffee_stages["signals"]["explicit_importance"] == coffee_stages["reranked"]
    assert coffee_stages["reranked"] < tea_stages["reranked"]
    assert coffee_stages["selected"] == 1
    assert tea_stages["selected"] is None
    exact = await cog.search_active("我喜欢茶", limit=1)
    assert [item.id for item in exact] == [tea.id]


async def test_sensitive_boundary_query_uses_explicit_importance_after_predicate_parse(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    noise_evidence = await cog.append_evidence(
        content="请记住我对噪音比较敏感，这是重要边界。", source="test"
    )
    noise = await cog.upsert_assertion(
        subject="user",
        predicate="sensitive_to",
        object="噪音",
        source_evidence_id=noise_evidence,
        confidence=0.88,
        importance=ImportanceSignal(
            level=ImportanceLevel.CRITICAL,
            basis=ImportanceBasis.EXPLICIT_BOUNDARY,
        ),
    )
    light_evidence = await cog.append_evidence(
        content="我对强光比较敏感。", source="test"
    )
    light = await cog.upsert_assertion(
        subject="user",
        predicate="sensitive_to",
        object="强光",
        source_evidence_id=light_evidence,
        confidence=0.99,
    )
    assert noise is not None and light is not None

    selected = await cog.search_active("我对什么敏感", limit=1)
    trace = await _last_trace(engine)
    noise_trace = next(item for item in trace["candidates"] if item["id"] == noise.id)
    light_trace = next(item for item in trace["candidates"] if item["id"] == light.id)

    assert [item.id for item in selected] == [noise.id]
    assert noise_trace["salience"]["present"] is True
    assert noise_trace["salience"]["level"] == 2
    assert noise_trace["salience"]["basis"] == "explicit_boundary"
    assert light_trace["salience"] == {
        "present": False,
        "level": 0,
        "basis": None,
        "status": None,
    }
    assert noise_trace["stage_ranks"]["baseline"] > light_trace["stage_ranks"]["baseline"]
    assert noise_trace["stage_ranks"]["reranked"] < light_trace["stage_ranks"]["reranked"]


async def test_trace_distinguishes_no_cue_from_explicit_low_importance(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    no_cue = await _remember(cog, "likes", "普通偏好")
    low_evidence = await cog.append_evidence(
        content="我喜欢降级偏好，这现在不重要。", source="test"
    )
    low = await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="降级偏好",
        source_evidence_id=low_evidence,
        importance=ImportanceSignal(
            level=ImportanceLevel.UNSPECIFIED,
            basis=ImportanceBasis.EXPLICIT_DEEMPHASIS,
        ),
    )
    assert low is not None

    await cog.search_active("我喜欢什么", limit=2)
    trace = await _last_trace(engine)
    no_cue_trace = next(item for item in trace["candidates"] if item["id"] == no_cue.id)
    low_trace = next(item for item in trace["candidates"] if item["id"] == low.id)

    assert no_cue_trace["salience"] == {
        "present": False,
        "level": 0,
        "basis": None,
        "status": None,
    }
    assert low_trace["salience"] == {
        "present": True,
        "level": 0,
        "basis": "explicit_deemphasis",
        "status": "active",
    }


async def test_importance_revisions_keep_evidence_and_unmarked_updates_preserve_signal(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    first_evidence = await cog.append_evidence(
        content="我喜欢咖啡，这对我的日常很重要。", source="test"
    )
    coffee = await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="咖啡",
        source_evidence_id=first_evidence,
        importance=ImportanceSignal(
            level=ImportanceLevel.IMPORTANT,
            basis=ImportanceBasis.EXPLICIT_IMPORTANCE,
        ),
    )
    assert coffee is not None

    repeated_priority_evidence = await cog.append_evidence(
        content="咖啡对我仍然很重要。", source="test"
    )
    repeated_priority = await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="咖啡",
        source_evidence_id=repeated_priority_evidence,
        importance=ImportanceSignal(
            level=ImportanceLevel.IMPORTANT,
            basis=ImportanceBasis.EXPLICIT_IMPORTANCE,
        ),
    )
    assert repeated_priority is not None and repeated_priority.importance_level == 1

    repeated_evidence = await cog.append_evidence(content="我也喜欢咖啡。", source="test")
    repeated = await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="咖啡",
        source_evidence_id=repeated_evidence,
    )
    assert repeated is not None and repeated.importance_level == 1

    deemphasis_evidence = await cog.append_evidence(
        content="我喜欢咖啡，这现在不重要。", source="test"
    )
    updated = await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="咖啡",
        source_evidence_id=deemphasis_evidence,
        importance=ImportanceSignal(
            level=ImportanceLevel.UNSPECIFIED,
            basis=ImportanceBasis.EXPLICIT_DEEMPHASIS,
        ),
    )
    assert updated is not None and updated.importance_level == 0

    async with engine.connect() as conn:
        history = (
            await conn.execute(
                text("""
                    SELECT level, basis, source_evidence_id, status
                    FROM assertion_salience WHERE assertion_id = :id ORDER BY rowid
                """),
                {"id": coffee.id},
            )
        ).all()
    assert history == [
        (1, "explicit_importance", first_evidence, "superseded"),
        (0, "explicit_deemphasis", deemphasis_evidence, "active"),
    ]
    assert repeated_evidence not in {row[2] for row in history}


async def test_late_event_stays_historical_and_temporal_query_uses_occurred_time(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    current_evidence = await cog.append_evidence(
        content="当前称呼",
        source="day-2",
        occurred_at="2026-01-03T00:00:00+00:00",
    )
    current = await cog.upsert_assertion(
        subject="user",
        predicate="name",
        object="当前称呼",
        source_evidence_id=current_evidence,
    )
    earliest_evidence = await cog.append_evidence(
        content="迟到的旧称呼",
        source="day-1",
        occurred_at="2026-01-01T00:00:00+00:00",
    )
    earliest = await cog.upsert_assertion(
        subject="user",
        predicate="name",
        object="旧称呼",
        source_evidence_id=earliest_evidence,
    )
    middle_evidence = await cog.append_evidence(
        content="迟到的中间称呼，这对我非常重要。",
        source="day-1-repair",
        occurred_at="2026-01-02T00:00:00+00:00",
    )
    middle = await cog.upsert_assertion(
        subject="user",
        predicate="name",
        object="中间称呼",
        source_evidence_id=middle_evidence,
        importance=ImportanceSignal(
            level=ImportanceLevel.IMPORTANT,
            basis=ImportanceBasis.EXPLICIT_IMPORTANCE,
        ),
    )
    assert current is not None and earliest is not None and middle is not None

    async with engine.connect() as conn:
        status_rows = (
            await conn.execute(
                text(
                    "SELECT object, status FROM assertions "
                    "WHERE id IN (:current, :earliest, :middle)"
                ),
                {
                    "current": current.id,
                    "earliest": earliest.id,
                    "middle": middle.id,
                },
            )
        ).all()
        statuses = {str(row.object): str(row.status) for row in status_rows}
        occurred_at = (
            await conn.execute(
                text(
                    "SELECT occurred_at FROM evidence_events WHERE id = :id"
                ),
                {"id": earliest_evidence},
            )
        ).scalar_one()

    assert statuses == {
        "当前称呼": "active",
        "旧称呼": "superseded",
        "中间称呼": "superseded",
    }
    assert occurred_at == "2026-01-01T00:00:00+00:00"
    assert [item.object for item in await cog.search_active("现在怎么称呼")] == ["当前称呼"]
    earliest_selected, trace_id = await retrieve_assertions(
        engine, "最早怎么称呼", limit=1
    )
    trace = await _last_trace(engine)
    assert [item.object for item in earliest_selected] == ["旧称呼"]
    candidates_by_id = {item["id"]: item for item in trace["candidates"]}
    middle_trace = candidates_by_id[middle.id]
    assert middle_trace["salience"] == {
        "present": True,
        "level": int(ImportanceLevel.IMPORTANT),
        "basis": ImportanceBasis.EXPLICIT_IMPORTANCE.value,
        "status": "active",
    }
    assert (
        middle_trace["stage_ranks"]["signals"]["explicit_importance"]
        < candidates_by_id[earliest.id]["stage_ranks"]["signals"]["explicit_importance"]
    )
    assert candidates_by_id[earliest.id]["stage_ranks"]["selected"] == 1
    assert middle_trace["stage_ranks"]["selected"] is None


async def test_importance_requires_evidence(engine: AsyncEngine, cog: CognitionStore) -> None:
    with pytest.raises(ValueError, match="requires source evidence"):
        await cog.upsert_assertion(
            subject="user",
            predicate="likes",
            object="咖啡",
            source_evidence_id=None,
            importance=ImportanceSignal(
                level=ImportanceLevel.IMPORTANT,
                basis=ImportanceBasis.EXPLICIT_IMPORTANCE,
            ),
        )


async def test_rank_fusion_keeps_salience_after_fused_relevance_and_never_adds_candidates() -> None:
    def fact(
        fact_id: str, object_value: str, *, confidence: float, importance_level: int = 0
    ) -> Assertion:
        return Assertion(
            id=fact_id,
            subject="user",
            predicate="likes",
            object=object_value,
            confidence=confidence,
            status="active",
            source_evidence_id=f"evidence-{fact_id}",
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-01T00:00:00+00:00",
            importance_level=importance_level,
        )

    coffee = fact("coffee", "咖啡", confidence=0.2, importance_level=1)
    tea = fact("tea", "茶", confidence=0.99)
    unrelated = fact("old", "旧值", confidence=1.0)

    concordant = fuse_ranked_assertions(
        [tea, coffee], [tea, coffee, unrelated], ranking_signals=DEFAULT_RANKING_SIGNALS
    )
    discordant = fuse_ranked_assertions(
        [tea, coffee], [coffee, tea, unrelated], ranking_signals=DEFAULT_RANKING_SIGNALS
    )

    assert [item.id for item in concordant] == ["tea", "coffee"]
    assert [item.id for item in discordant] == ["coffee", "tea"]
    assert "old" not in {item.id for item in concordant + discordant}


async def test_injected_ranking_signal_is_a_separate_relevance_tiebreaker(
    engine: AsyncEngine,
) -> None:
    class PreferTea:
        name = "test_prefer_tea"

        def score(self, assertion: Assertion) -> float:
            return 1.0 if assertion.object == "茶" else 0.0

    cog = CognitionStore(
        engine,
        ranking_registry=RankingSignalRegistry.from_signals((PreferTea(),)),
    )
    coffee_evidence = await cog.append_evidence(content="我喜欢咖啡。", source="test")
    coffee = await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="咖啡",
        source_evidence_id=coffee_evidence,
        confidence=0.99,
    )
    tea_evidence = await cog.append_evidence(content="我喜欢茶。", source="test")
    tea = await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="茶",
        source_evidence_id=tea_evidence,
        confidence=0.2,
    )
    assert coffee is not None and tea is not None

    selected = await cog.search_active("我喜欢什么", limit=1)
    trace = await _last_trace(engine)
    tea_trace = next(item for item in trace["candidates"] if item["id"] == tea.id)

    assert [item.id for item in selected] == [tea.id]
    assert selected[0].confidence == pytest.approx(0.2)
    assert tea_trace["rank_signals"]["test_prefer_tea"] == 1.0
    assert tea_trace["stage_ranks"]["signals"]["test_prefer_tea"] == 1
    assert "test_prefer_tea" not in tea_trace["scores"]


async def test_bare_open_question_lists_its_own_predicate(engine: AsyncEngine) -> None:
    """An emptied object slot must not keep demanding an exact object match.

    我不喜欢什么？ resolved the predicate, recognised 什么 as not an object, and blanked
    it -- but the reading still said "match this object", and matching an empty anchor is
    impossible, so the question could never be answered by any row. A bare 什么/哪些 asks
    for every fact of the predicate it rides on.
    """
    cog = CognitionStore(engine)
    await _remember(cog, "likes", "摄影")
    noisy = await _remember(cog, "dislikes", "噪音")

    assert [item.id for item in await cog.search_active("我不喜欢什么？", limit=3)] == [noisy.id]
    assert [item.id for item in await cog.search_active("我讨厌什么？", limit=3)] == [noisy.id]


async def test_category_question_does_not_become_a_blanket_predicate_listing(
    engine: AsyncEngine,
) -> None:
    """Guard: only a bare 什么 promotes; 什么运动 still asks for that category."""
    cog = CognitionStore(engine)
    await _remember(cog, "likes", "摄影")

    assert await cog.search_active("我喜欢什么运动？", limit=3) == []


@pytest.mark.parametrize("word", ["什么", "哪些"])
@pytest.mark.parametrize(
    ("cue", "expected"),
    [("喜欢", "摄影"), ("很喜欢", "摄影"), ("不喜欢", "噪音"), ("讨厌", "噪音")],
)
async def test_a_bare_open_question_lists_the_predicate_it_rides_on(
    word: str, cue: str, expected: str
) -> None:
    """Class fence, not the reported instance.

    Every preference cue that reaches the specific-fact frame resolves a predicate,
    recognises the question word is not an object, and blanks it. If the reading still
    demands an object match, no row can ever answer -- so the whole table of cues is
    pinned here rather than 我不喜欢什么？ alone.
    """
    facts = [
        Assertion(
            id="like",
            subject="user",
            predicate="likes",
            object="摄影",
            confidence=1.0,
            status="active",
            source_evidence_id="e-1",
            created_at="2026-09-22T00:00:00+00:00",
            updated_at="2026-09-22T00:00:00+00:00",
        ),
        Assertion(
            id="hate",
            subject="user",
            predicate="dislikes",
            object="噪音",
            confidence=1.0,
            status="active",
            source_evidence_id="e-2",
            created_at="2026-09-22T00:00:00+00:00",
            updated_at="2026-09-22T00:00:00+00:00",
        ),
    ]

    assert [item.object for item in facts_for_query(f"我{cue}{word}？", facts)] == [expected]


async def test_injected_ranking_signal_is_applied_after_relevance_and_confidence(
    engine: AsyncEngine,
) -> None:
    class PreferTea:
        name = "test_prefer_tea"

        def score(self, assertion: Assertion) -> float:
            return 1.0 if assertion.object == "茶" else 0.0

    cog = CognitionStore(engine, ranking_signals=(PreferTea(),))
    coffee_evidence = await cog.append_evidence(content="我喜欢咖啡。", source="test")
    coffee = await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="咖啡",
        source_evidence_id=coffee_evidence,
        confidence=0.99,
    )
    tea_evidence = await cog.append_evidence(content="我喜欢茶。", source="test")
    tea = await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="茶",
        source_evidence_id=tea_evidence,
        confidence=0.2,
    )
    assert coffee is not None and tea is not None

    selected = await cog.search_active("我喜欢什么", limit=1)
    trace = await _last_trace(engine)
    tea_trace = next(item for item in trace["candidates"] if item["id"] == tea.id)

    assert [item.id for item in selected] == [tea.id]
    assert selected[0].confidence == pytest.approx(0.2)
    assert tea_trace["rank_signals"]["test_prefer_tea"] == 1.0
    assert "test_prefer_tea" not in tea_trace["scores"]
    exact = await cog.search_active("我喜欢咖啡", limit=1)
    assert [item.id for item in exact] == [coffee.id]


async def test_duplicate_ranking_signal_names_are_rejected(engine: AsyncEngine) -> None:
    class DuplicateSignal:
        name = "duplicate"

        def score(self, assertion: Assertion) -> float:
            return 0.0

    signal = DuplicateSignal()
    with pytest.raises(ValueError, match="ranking signal names must be unique"):
        CognitionStore(engine, ranking_signals=(signal, signal))


async def test_ranking_signal_registry_is_immutable_and_allow_list_selectable() -> None:
    class PreferTea:
        name = "test_prefer_tea"

        def score(self, assertion: Assertion) -> float:
            return 1.0 if assertion.object == "茶" else 0.0

    class PreferCoffee:
        name = "test_prefer_coffee"

        def score(self, assertion: Assertion) -> float:
            return 1.0 if assertion.object == "咖啡" else 0.0

    registry = RankingSignalRegistry.from_signals((PreferTea(),))
    extended = registry.register(PreferCoffee())

    assert [signal.name for signal in registry.select()] == ["test_prefer_tea"]
    assert [signal.name for signal in extended.select()] == [
        "test_prefer_tea",
        "test_prefer_coffee",
    ]
    assert [signal.name for signal in extended.select(("test_prefer_coffee",))] == [
        "test_prefer_coffee"
    ]
    with pytest.raises(ValueError, match="unknown ranking signal"):
        extended.select(("not-registered",))
    with pytest.raises(ValueError, match="ranking signal names must be unique"):
        RankingSignalRegistry.from_signals((PreferTea(), PreferTea()))


async def test_ranking_registry_and_legacy_tuple_cannot_be_mixed(
    engine: AsyncEngine,
) -> None:
    class Signal:
        name = "test_signal"

        def score(self, assertion: Assertion) -> float:
            return 0.0

    signal = Signal()
    with pytest.raises(ValueError, match="ranking_signals or ranking_registry"):
        CognitionStore(
            engine,
            ranking_signals=(signal,),
            ranking_registry=RankingSignalRegistry.from_signals((signal,)),
        )


async def test_salient_prefetch_recovers_target_outside_neutral_candidate_limit(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    important: Assertion | None = None
    for index in range(70):
        evidence = await cog.append_evidence(
            content=f"偏好编号 {index}", source="test"
        )
        signal = (
            ImportanceSignal(
                level=ImportanceLevel.CRITICAL,
                basis=ImportanceBasis.EXPLICIT_BOUNDARY,
            )
            if index == 69
            else None
        )
        assertion = await cog.upsert_assertion(
            subject="user",
            predicate="likes",
            object=f"偏好{index:02d}",
            source_evidence_id=evidence,
            confidence=0.2 if index == 69 else 0.9,
            importance=signal,
        )
        assert assertion is not None
        if index == 69:
            important = assertion

    assert important is not None
    neutral_selected, neutral_trace_id = await _retrieve_assertions_with_prefetch_policy(
        engine,
        "我喜欢什么",
        limit=1,
        prefetch_policy=NEUTRAL_PREFETCH_POLICY,
    )
    neutral_trace = await _trace_by_id(engine, neutral_trace_id)
    neutral_ids = {item["id"] for item in neutral_trace["candidates"] if "id" in item}
    assert len(neutral_ids) == 64
    assert important.id not in neutral_ids
    assert all(item.id != important.id for item in neutral_selected)

    selected, trace_id = await retrieve_assertions(engine, "我喜欢什么", limit=1)
    trace = await _trace_by_id(engine, trace_id)
    assert [item.id for item in selected] == [important.id]
    important_trace = next(item for item in trace["candidates"] if item.get("id") == important.id)
    assert important_trace["stage_ranks"]["routes"]["user_predicate"] == 1
    assert important_trace["stage_ranks"]["selected"] == 1
    assert len([item for item in trace["candidates"] if "id" in item]) == 64


async def test_pet_assertions_are_multivalued_and_explicit_importance_ranks_evidence(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    pet_assertions: dict[str, Assertion] = {}
    for object_value, evidence_text, confidence in (
        ("金鱼", "我养了金鱼，这对我很重要。", 0.62),
        ("猫", "我家里养猫。", 0.98),
    ):
        extracted = extract_user_assertions(evidence_text)
        assert len(extracted) == 1
        evidence_id = await cog.append_evidence(content=evidence_text, source="test")
        assertion = await cog.upsert_assertion(
            subject="user",
            predicate=str(extracted[0]["predicate"]),
            object=str(extracted[0]["object"]),
            source_evidence_id=evidence_id,
            confidence=confidence,
            importance=importance_signal_from_fields(extracted[0]),
        )
        assert assertion is not None
        pet_assertions[object_value] = assertion

    selected_all = await cog.search_active("养了什么", limit=5)
    selected, trace_id = await retrieve_assertions(engine, "养了什么", limit=1)
    trace = await _trace_by_id(engine, trace_id)
    candidates_by_id = {item["id"]: item for item in trace["candidates"]}
    important = pet_assertions["金鱼"]
    routine = pet_assertions["猫"]

    assert {item.object for item in selected_all} == {"金鱼", "猫"}
    assert [item.id for item in selected] == [important.id]
    assert (
        candidates_by_id[important.id]["stage_ranks"]["signals"]["explicit_importance"]
        < candidates_by_id[routine.id]["stage_ranks"]["signals"]["explicit_importance"]
    )
    assert candidates_by_id[important.id]["salience"] == {
        "present": True,
        "level": int(ImportanceLevel.IMPORTANT),
        "basis": ImportanceBasis.EXPLICIT_IMPORTANCE.value,
        "status": "active",
    }
    assert candidates_by_id[routine.id]["salience"] == {
        "present": False,
        "level": 0,
        "basis": None,
        "status": None,
    }


async def test_forgetting_fact_invalidates_its_importance_revision(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    evidence = await cog.append_evidence(
        content="我喜欢咖啡，这很重要。", source="test"
    )
    assertion = await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="咖啡",
        source_evidence_id=evidence,
        importance=ImportanceSignal(
            level=ImportanceLevel.IMPORTANT,
            basis=ImportanceBasis.EXPLICIT_IMPORTANCE,
        ),
    )
    assert assertion is not None

    assert await cog.forget_assertion(assertion.id)
    async with engine.connect() as conn:
        status = (
            await conn.execute(
                text("SELECT status FROM assertion_salience WHERE assertion_id = :id"),
                {"id": assertion.id},
            )
        ).scalar_one()
    assert status == "invalidated"


@pytest.mark.parametrize(
    ("query", "predicate", "value"),
    [
        ("我叫什么名字", "name", "阿策"),
        ("你还记得我叫什么？", "name", "阿策"),
        ("请问，我的名字是什么呢？", "name", "阿策"),
        ("我住在哪里", "lives_in", "上海"),
        ("你知道我住在哪儿吗？", "lives_in", "上海"),
        ("我喜欢什么", "likes", "咖啡"),
        ("我有什么爱好？", "likes", "咖啡"),
        ("你还记得我喜欢咖啡吗", "likes", "咖啡"),
        ('你还记得我喜欢“咖啡”吗? (("', "likes", "咖啡"),
        ("你还记得我喜欢iced coffee吗？", "likes", "iced coffee"),
        ("我住在上海吗？", "lives_in", "上海"),
        ("你还记得阿策吗？", "name", "阿策"),
    ],
)
async def test_natural_chinese_queries(
    engine: AsyncEngine, cog: CognitionStore, query: str, predicate: str, value: str
) -> None:
    expected = await _remember(cog, predicate, value)
    await _remember(cog, predicate, value, subject="self")
    hits = await cog.search_active(query)
    if query == "你还记得阿策吗？":
        assert expected.id in {a.id for a in hits}
    else:
        assert [a.id for a in hits] == [expected.id]


@pytest.mark.parametrize(
    "query",
    [
        "你喜欢什么颜色",
        "我喜欢什么颜色",
        "你喜欢咖啡吗",
        "你还记得我喜欢红茶吗",
        "你还记得我喜欢拿铁咖啡吗",
        "你还记得我喜欢咖啡豆吗",
        "你还记得我叫什么名字吗，还是你叫什么名字？",
        "你还记得我住在海口吗",
        "火星基地",
    ],
)
async def test_unknown_queries_abstain(
    engine: AsyncEngine, cog: CognitionStore, query: str
) -> None:
    await _remember(cog, "name", "阿策")
    await _remember(cog, "likes", "咖啡")
    await _remember(cog, "lives_in", "上海")
    assert await cog.search_active(query) == []
    trace = await _last_trace(engine)
    assert trace["purpose"] == "answer"
    assert trace["selected"] == []


async def test_unknown_cue_does_not_fall_back_to_other_user_facts(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    await _remember(cog, "name", "阿策")
    await _remember(cog, "likes", "咖啡", subject="self")
    assert await cog.search_active("我有什么爱好？") == []


@pytest.mark.parametrize("status", ["superseded", "deleted", "archived"])
@pytest.mark.parametrize("query", ["咖啡", "我喜欢什么", "你还记得我喜欢咖啡吗"])
async def test_inactive_assertions_are_excluded_even_with_stale_fts(
    engine: AsyncEngine, cog: CognitionStore, status: str, query: str
) -> None:
    assertion = await _remember(cog, "likes", "咖啡")
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE assertions SET status = :status WHERE id = :id"),
            {"status": status, "id": assertion.id},
        )
    assert await cog.search_active(query) == []
    assert (await _last_trace(engine))["candidates"] == []


@pytest.mark.parametrize(
    "target_type", ["assertion", "assertion_key", "evidence", "evidence_event"]
)
@pytest.mark.parametrize("query", ["咖啡", "我喜欢什么", "你还记得我喜欢咖啡吗"])
async def test_tombstones_filter_all_routes(
    engine: AsyncEngine, cog: CognitionStore, target_type: str, query: str
) -> None:
    assertion = await _remember(cog, "likes", "咖啡")
    target_id = {
        "assertion": assertion.id,
        "assertion_key": "user:likes",
        "evidence": assertion.source_evidence_id,
        "evidence_event": assertion.source_evidence_id,
    }[target_type]
    assert target_id is not None
    await cog.tombstone(target_type, target_id)
    assert await cog.search_active(query) == []
    assert (await _last_trace(engine))["candidates"] == []


@pytest.mark.parametrize(
    "target_type", ["assertion", "assertion_key", "evidence", "evidence_event"]
)
async def test_temporal_retrieval_does_not_resurface_tombstoned_assertions(
    engine: AsyncEngine, cog: CognitionStore, target_type: str
) -> None:
    assertion = await _remember(cog, "name", "阿策")
    target_id = {
        "assertion": assertion.id,
        "assertion_key": "user:name",
        "evidence": assertion.source_evidence_id,
        "evidence_event": assertion.source_evidence_id,
    }[target_type]
    assert target_id is not None
    await cog.tombstone(target_type, target_id)

    assert await cog.search_active("最早怎么称呼") == []
    assert (await _last_trace(engine))["candidates"] == []


async def test_missing_evidence_cannot_answer(engine: AsyncEngine, cog: CognitionStore) -> None:
    assertion = await _remember(cog, "likes", "咖啡")
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE assertions SET source_evidence_id = 'missing' WHERE id = :id"),
            {"id": assertion.id},
        )
    assert await cog.search_active("我喜欢什么") == []


@pytest.mark.parametrize("value", ["红茶", "咖啡"])
async def test_new_accepted_evidence_outlives_legacy_key_tombstones(
    engine: AsyncEngine, cog: CognitionStore, value: str
) -> None:
    old = await _remember(cog, "likes", "咖啡")
    await cog.tombstone("assertion_key", "user:likes")
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE evidence_events SET recorded_at = '2026-01-01' WHERE id = :id"),
            {"id": old.source_evidence_id},
        )
        await conn.execute(text("UPDATE memory_tombstones SET created_at = '2026-02-01'"))
    assert await cog.search_active("我喜欢什么") == []
    evidence = await cog.append_evidence(content=f"我喜欢{value}", source="test")
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE evidence_events SET recorded_at = '2026-03-01' WHERE id = :id"),
            {"id": evidence},
        )
    accepted = await cog.upsert_assertion(
        subject="user", predicate="likes", object=value, source_evidence_id=evidence
    )
    assert accepted is not None
    for query in (value, "我喜欢什么", f"你还记得我喜欢{value}吗"):
        assert [a.id for a in await cog.search_active(query)] == [accepted.id]
    await cog.tombstone("evidence", evidence)
    assert await cog.search_active("我喜欢什么") == []


@pytest.mark.parametrize("first_action", ["search", "forget"])
async def test_retrieval_and_forget_serialize_candidates_and_traces(
    engine: AsyncEngine, cog: CognitionStore, monkeypatch: pytest.MonkeyPatch, first_action: str
) -> None:
    assertion = await _remember(cog, "likes", "咖啡")
    writer_acquired = asyncio.Event()
    release_writer = asyncio.Event()
    second_started = asyncio.Event()
    original_execute = AsyncConnection.execute
    first_task = second_task = None

    async def execute(conn, statement, *args, **kwargs):
        task = asyncio.current_task()
        if task is second_task:
            second_started.set()
        result = await original_execute(conn, statement, *args, **kwargs)
        sql = "".join(str(statement).split())
        if task is first_task and sql == (
            "UPDATEmemory_context_stateSETrevision=revisionWHEREid=1"
        ):
            writer_acquired.set()
            await release_writer.wait()
        return result

    monkeypatch.setattr(AsyncConnection, "execute", execute)

    async def action(name: str):
        if name == "search":
            return await cog.search_active("我喜欢什么")
        return await cog.forget_assertion(assertion.id)

    try:
        first_task = asyncio.create_task(action(first_action))
        await asyncio.wait_for(writer_acquired.wait(), timeout=3)
        second_task = asyncio.create_task(
            action("forget" if first_action == "search" else "search")
        )
        await asyncio.wait_for(second_started.wait(), timeout=3)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.shield(second_task), timeout=0.05)
        release_writer.set()
        first_result, second_result = await asyncio.wait_for(
            asyncio.gather(first_task, second_task), timeout=3
        )
    finally:
        release_writer.set()
        tasks = [task for task in (first_task, second_task) if task is not None]
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    if first_action == "search":
        assert [a.id for a in first_result] == [assertion.id]
        assert second_result is True
        async with engine.connect() as conn:
            assert (
                await conn.execute(text("SELECT COUNT(*) FROM memory_retrieval_traces"))
            ).scalar_one() == 0
    else:
        assert first_result is True
        assert second_result == []
        trace = await _last_trace(engine)
        assert trace["candidates"] == trace["selected"] == []


async def test_correction_and_forgetting(engine: AsyncEngine, cog: CognitionStore) -> None:
    old = await _remember(cog, "name", "阿策")
    current = await _remember(cog, "name", "小策")
    assert [a.id for a in await cog.search_active("我叫什么名字")] == [current.id]
    assert await cog.search_active(old.object) == []
    await cog.forget_assertion(current.id)
    assert await cog.search_active("你还记得我叫什么？") == []


@pytest.mark.parametrize(
    "query", ['"', "() : * - +", '" OR NOT NEAR ( ) { } : *', "未知' OR 1=1 --", "咖*"]
)
async def test_fts_punctuation_is_never_query_syntax(
    engine: AsyncEngine, cog: CognitionStore, query: str
) -> None:
    expected = await _remember(cog, "likes", "咖啡")
    assert await cog.search_active(query) == []
    assert [a.id for a in await cog.search_active('"咖啡")* :')] == [expected.id]


async def test_fts_operators_and_latin_boundaries_are_literal(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    operator = await _remember(cog, "label", "OR", subject="project")
    await _remember(cog, "name", "Anna")
    assert [a.id for a in await cog.search_active("OR")] == [operator.id]
    assert await cog.search_active("Ann") == []


async def test_exact_entities_rank_ahead_of_lexical_matches_deterministically(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    exact = await _remember(cog, "likes", "咖啡")
    also_exact = await _remember(cog, "dislikes", "咖啡", subject="self")
    partial = await _remember(cog, "topic", "咖啡文化", subject="world")
    weak = await _remember(cog, "topic", "咖喱", subject="world:other")
    first = await cog.search_active("咖啡")
    second = await cog.search_active("咖啡")
    # The invariant is "both exacts outrank the lexical partial, identically every
    # time". The order *within* the tie belongs to the recency tie-break, so it is
    # asserted by name in test_tied_candidates_are_ordered_by_event_recency.
    expected_ids = [a.id for a in first]
    assert [a.id for a in second] == expected_ids
    assert set(expected_ids[:2]) == {exact.id, also_exact.id}
    assert expected_ids[2:] == [partial.id]
    trace = await _last_trace(engine)
    assert trace["query"] == "咖啡"
    assert trace["selected"] == expected_ids
    candidates = {c["id"]: c for c in trace["candidates"]}
    assert candidates[exact.id]["routes"] == ["entity_exact", "fts_literal"]
    assert candidates[exact.id]["source_evidence_id"] == exact.source_evidence_id
    assert candidates[exact.id]["score"] > candidates[partial.id]["score"]
    assert candidates[weak.id]["eligible"] is False
    assert candidates[weak.id]["score"] == 0


async def test_tied_candidates_are_ordered_by_event_recency(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    """Equal score and equal confidence fall back to event recency, never to the UUID.

    The last tie-break used to be ``assertion.id``, so a predicate-only question over
    several facts sharing a predicate returned them in a run-dependent order: the same
    question surfaced different memories on different runs and the offline quality gate
    flapped. The fixture is adversarial on purpose — the fact holding the *smaller* id
    is given the *older* event time — so id luck cannot make this pass.
    """
    coffee = await _remember(cog, "likes", "咖啡")
    tea = await _remember(cog, "likes", "茶")
    assert coffee.id != tea.id
    smaller, larger = sorted((coffee, tea), key=lambda item: item.id)
    await _set_occurred_at(engine, smaller.source_evidence_id, "2026-01-01T00:00:00+00:00")
    await _set_occurred_at(engine, larger.source_evidence_id, "2026-06-01T00:00:00+00:00")

    first = await _selected(engine, "她平常爱吃啥")
    second = await _selected(engine, "她平常爱吃啥")
    assert [item.id for item in first] == [larger.id, smaller.id]
    assert [item.id for item in second] == [larger.id, smaller.id]

    trace = await _last_trace(engine)
    assert trace["selected"] == [larger.id, smaller.id]
    candidates = {candidate["id"]: candidate for candidate in trace["candidates"]}
    assert set(candidates) == {coffee.id, tea.id}
    recent, stale = candidates[larger.id], candidates[smaller.id]
    # The tie has to be real for the tie-break to be the explanation.
    assert recent["score"] == stale["score"]
    assert recent["rank_signals"] == stale["rank_signals"]
    assert recent["eligible"] is True
    assert stale["eligible"] is True
    assert recent["event_time"] == "2026-06-01T00:00:00+00:00"
    assert stale["event_time"] == "2026-01-01T00:00:00+00:00"
    assert recent["stage_ranks"]["reranked"] < stale["stage_ranks"]["reranked"]


async def test_predicate_trace_identifies_its_route(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    expected = await _remember(cog, "name", "阿策")
    assert [a.id for a in await cog.search_active("我叫什么名字")] == [expected.id]
    trace = await _last_trace(engine)
    assert trace["selected"] == [expected.id]
    assert trace["candidates"][0]["routes"] == ["user_predicate"]
    assert trace["candidates"][0]["scores"]["user_predicate"] > 0


@pytest.mark.parametrize(("limit", "expected"), [(-10, 1), (0, 1), (1, 1), (8, 8), (9999, 50)])
async def test_limit_and_candidate_pool_are_bounded(
    engine: AsyncEngine, cog: CognitionStore, limit: int, expected: int
) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO assertions
                    (id, subject, predicate, object, confidence, status, created_at, updated_at)
                VALUES (:id, :subject, 'topic', '咖啡', 1.0, 'active', '2026-09-19', '2026-09-19')
                """
            ),
            [{"id": f"a-{i:04}", "subject": f"topic-{i}"} for i in range(200)],
        )
        await conn.execute(
            text(
                """
                INSERT INTO assertion_search (assertion_id, subject, predicate, object)
                VALUES (:id, :subject, 'topic', :object)
                """
            ),
            [
                {"id": f"a-{i:04}", "subject": f"topic-{i}", "object": preprocess_chinese("咖啡")}
                for i in range(200)
            ],
        )
    hits = await cog.search_active("咖啡", limit=limit)
    assert [a.id for a in hits] == [f"a-{i:04}" for i in range(expected)]
    trace = await _last_trace(engine)
    assert expected <= len(trace["candidates"]) <= 128
    assert trace["selected"] == [a.id for a in hits]


@pytest.mark.parametrize("limit", [None, "invalid", float("inf"), float("nan")])
async def test_invalid_limit_uses_bounded_default(
    engine: AsyncEngine, cog: CognitionStore, limit: object
) -> None:
    assertion = await _remember(cog, "likes", "咖啡")
    assert [a.id for a in await cog.search_active("咖啡", limit=limit)] == [assertion.id]


async def test_blank_and_overlong_queries_abstain(engine: AsyncEngine, cog: CognitionStore) -> None:
    await _remember(cog, "likes", "咖啡")
    for query in ("", "  \n\t  ", "\u3000"):
        assert await cog.search_active(query) == []
    async with engine.connect() as conn:
        assert (
            await conn.execute(text("SELECT COUNT(*) FROM memory_retrieval_traces"))
        ).scalar_one() == 0
    assert await cog.search_active("我喜欢什么" + " " * 10000) == []
    trace = await _last_trace(engine)
    assert len(trace["query"]) <= 512
    assert trace["candidates"] == trace["selected"] == []


async def test_facts_for_query_keeps_time_conflict_and_abstain() -> None:
    tea = Assertion(
        id="tea",
        subject="user",
        predicate="likes",
        object="茶",
        confidence=1.0,
        status="superseded",
        source_evidence_id="day-1",
        created_at="2026-09-20T00:00:00+00:00",
        updated_at="2026-09-21T00:00:00+00:00",
    )
    coffee = Assertion(
        id="coffee",
        subject="user",
        predicate="likes",
        object="咖啡",
        confidence=1.0,
        status="active",
        source_evidence_id="day-2",
        created_at="2026-09-21T00:00:00+00:00",
        updated_at="2026-09-21T00:00:00+00:00",
    )
    old_name = Assertion(
        id="old-name",
        subject="user",
        predicate="name",
        object="阿策",
        confidence=1.0,
        status="superseded",
        source_evidence_id="day-1",
        created_at="2026-09-20T00:00:00+00:00",
        updated_at="2026-09-22T00:00:00+00:00",
    )
    new_name = Assertion(
        id="new-name",
        subject="user",
        predicate="name",
        object="小策",
        confidence=1.0,
        status="active",
        source_evidence_id="day-3",
        created_at="2026-09-22T00:00:00+00:00",
        updated_at="2026-09-22T00:00:00+00:00",
    )
    facts = [tea, coffee, old_name, new_name]
    assert [item.object for item in facts_for_query("这个人喜欢的东西是什么", facts)] == ["咖啡"]
    assert [item.object for item in facts_for_query("她怎么称呼", facts)] == ["小策"]
    assert [item.object for item in facts_for_query("最早怎么称呼", facts)] == ["阿策"]
    assert [item.object for item in facts_for_query("现在怎么称呼", facts)] == ["小策"]
    assert facts_for_query("这个人落脚在哪", facts) == []
    assert facts_for_query("这个人喜欢什么颜色", facts) == []
    earliest = encode_query_for_embedding("最早怎么称呼")
    now = encode_query_for_embedding("现在怎么称呼")
    color = encode_query_for_embedding("这个人喜欢什么颜色")
    home = encode_query_for_embedding("这个人落脚在哪")
    likes = encode_query_for_embedding("这个人喜欢的东西是什么")
    assert "时效最早" in earliest and "历史称呼" in earliest
    assert "最早怎么称呼" in earliest
    assert "时效现在" in now and "当前称呼" in now
    assert "颜色" in color
    assert "喜欢的东西" in color
    assert "这个人喜欢什么颜色" in color
    assert "住址" in home and "落脚地" in home
    assert "时效现在" not in home
    assert "喜欢的东西" in likes and "当前喜欢" in likes
    drink = encode_query_for_embedding("我喜欢喝什么")
    plain = encode_query_for_embedding("我喜欢什么")
    assert drink != plain
    assert "喝" in drink
    assert "喝" not in plain
    old_text = encode_fact_for_embedding(old_name)
    new_text = encode_fact_for_embedding(new_name)
    tea_text = encode_fact_for_embedding(tea)
    coffee_text = encode_fact_for_embedding(coffee)
    assert "时效最早" in old_text and "阿策" in old_text and "历史称呼" in old_text
    assert "时效现在" in new_text and "小策" in new_text and "当前称呼" in new_text
    assert "时效最早" in tea_text and "历史喜欢" in tea_text
    assert "时效现在" in coffee_text and "咖啡" in coffee_text
    assert VECTOR_ABSTAIN_MIN_COSINE > 0
    low = nearest_or_abstain([1.0, 0.0], {"coffee": [0.0, 1.0]})
    assert low == ("abstain", 0.0)
    hit = nearest_or_abstain([1.0, 0.0], {"coffee": [1.0, 0.0]})
    assert hit[0] == "coffee"
    library = {
        "coffee": [1.0, 0.0, 0.0],
        "job": [0.0, 1.0, 0.0],
        "pet": [0.0, 0.0, 1.0],
        "season": [0.5, 0.5, 0.0],
    }
    far = nearest_or_abstain([0.0, 0.0, 1.0], {"coffee": library["coffee"], "job": library["job"]})
    assert far == ("abstain", 0.0)
    assert query_needs_semantic_rewrite("人家平时怎么叫她")
    # Resolved offline by the interpreter registry, so no Provider budget is spent.
    assert not query_needs_semantic_rewrite("她平常爱吃啥")
    assert not query_needs_semantic_rewrite("她做什么工作")
    assert not query_needs_semantic_rewrite("她养了什么")
    assert not query_needs_semantic_rewrite("她喜欢什么季节")
    # 不爱吃 covers three characters of the focus against 爱吃+吃's two, so dislikes
    # wins the coverage comparison outright and no Provider budget is spent.
    assert not query_needs_semantic_rewrite("她不爱吃啥")
    # Genuinely equal coverage still refuses: 不喜爱 and 喜爱+爱喝+喝 each explain
    # three characters, and a polarity guess here would be a wrong answer.
    assert query_needs_semantic_rewrite("她平日不喜爱喝什么")
    open_paraphrases = (
        "她从前对外怎么自称",
        "她户口本上写啥",
        "别人给她取过什么外号",
        "她听什么歌",
        "她对什么上瘾",
        "她开什么车",
        "她过敏什么",
    )
    embed_texts = {text for item in PREDICATE_PROTOTYPES for text in item.embed_texts}
    for query in open_paraphrases:
        assert query_needs_semantic_rewrite(query)
        assert query not in embed_texts
    assert not query_needs_semantic_rewrite("现在怎么称呼")
    assert not query_needs_semantic_rewrite("她今年多大了")
    assert not query_needs_semantic_rewrite("这个人喜欢什么颜色")
    proto = match_query_prototype(
        [1.0, 0.0],
        {
            "name-now": [1.0, 0.0],
            "likes-now": [0.0, 1.0],
            "lives-in": [0.4, 0.4],
        },
    )
    assert proto is not None and proto.id == "name-now"
    assert proto.canonical_query == "现在怎么称呼"
    likes_exemplars = match_query_prototype(
        [0.0, 1.0],
        {
            "likes-now": [[0.1, 0.2], [0.0, 1.0]],
            "color": [0.2, 0.2],
            "job": [0.3, 0.1],
        },
    )
    assert likes_exemplars is not None and likes_exemplars.id == "likes-now"
    dislike_exemplars = match_query_prototype(
        [0.0, 1.0],
        {
            "likes-now": [0.3, 0.4],
            "dislikes-now": [[0.2, 0.2], [0.0, 1.0]],
            "pet": [0.1, 0.1],
        },
    )
    assert dislike_exemplars is not None and dislike_exemplars.id == "dislikes-now"
    pet_hit = match_query_prototype(
        [1.0, 0.0],
        {
            "likes-now": [0.4, 0.3],
            "pet": [[1.0, 0.0], [0.9, 0.1]],
            "season": [0.1, 0.2],
        },
    )
    assert pet_hit is not None and pet_hit.id == "pet"
    assert pet_hit.predicate == "has_pet" and not pet_hit.unrecorded
    likes_proto = next(item for item in PREDICATE_PROTOTYPES if item.id == "likes-now")
    assert "平常爱吃什么" not in likes_proto.embed_texts
    assert "喜欢吃什么" not in likes_proto.embed_texts
    assert "平常喝什么" in likes_proto.embed_texts
    dislike_proto = next(item for item in PREDICATE_PROTOTYPES if item.id == "dislikes-now")
    assert "不爱吃什么" not in dislike_proto.embed_texts
    assert "讨厌什么" in dislike_proto.embed_texts
    pet_proto = next(item for item in PREDICATE_PROTOTYPES if item.id == "pet")
    assert pet_proto.predicate == "has_pet" and not pet_proto.unrecorded
    assert "家里养什么" in pet_proto.embed_texts
    job_proto = match_query_prototype(
        [0.0, 0.0, 1.0],
        {
            "job": [0.0, 0.0, 1.0],
            "age": [0.0, 1.0, 0.0],
            "likes-now": [1.0, 0.0, 0.0],
        },
    )
    assert job_proto is not None and job_proto.id == "job"
    assert job_proto.predicate == "works_as" and not job_proto.unrecorded
    tied = match_query_prototype(
        [1.0, 1.0],
        {"name-now": [1.0, 0.0], "likes-now": [0.0, 1.0]},
    )
    assert tied is None
    weak = match_query_prototype([1.0, 0.0], {"likes-now": [0.0, 1.0]})
    assert weak is None
    current_name = next(item for item in PREDICATE_PROTOTYPES if item.id == "name-now")
    earliest = align_prototype_with_query("她以前别人怎么叫", current_name)
    assert earliest is not None and earliest.id == "name-earliest"
    now = align_prototype_with_query("人家平时怎么叫她", current_name)
    assert now is not None and now.id == "name-now"
    former = align_prototype_with_query("她从前对外怎么自称", current_name)
    assert former is not None and former.id == "name-earliest"
    song = match_query_prototype(
        [0.0, 1.0],
        {"likes-now": [0.0, 1.0], "color": [1.0, 0.0], "name-now": [0.2, 0.2]},
        query="她听什么歌",
    )
    assert song is None
    eat = match_query_prototype(
        [0.0, 1.0],
        {"likes-now": [0.0, 1.0], "color": [1.0, 0.0]},
        query="她平常爱吃啥",
    )
    assert eat is not None and eat.id == "likes-now"
    dislike_food = match_query_prototype(
        [0.0, 1.0],
        {"dislikes-now": [0.0, 1.0], "color": [1.0, 0.0]},
        query="她不爱吃啥",
    )
    assert dislike_food is not None and dislike_food.id == "dislikes-now"
    drink = match_query_prototype(
        [0.0, 1.0],
        {"likes-now": [0.0, 1.0], "color": [1.0, 0.0]},
        query="那位平常喜欢喝什么",
    )
    assert drink is not None and drink.id == "likes-now"
    dislike = match_query_prototype(
        [0.0, 1.0],
        {"dislikes-now": [0.0, 1.0], "likes-now": [1.0, 0.0]},
        query="她讨厌什么",
    )
    assert dislike is not None and dislike.id == "dislikes-now"
    nick = match_query_prototype(
        [1.0, 0.0],
        {"name-now": [1.0, 0.0], "likes-now": [0.0, 1.0]},
        query="别人给她取过什么外号",
    )
    assert nick is None
    job = Assertion(
        id="job",
        subject="user",
        predicate="works_as",
        object="工程师",
        confidence=1.0,
        status="active",
        source_evidence_id="day-4",
        created_at="2026-09-22T01:00:00+00:00",
        updated_at="2026-09-22T01:00:00+00:00",
    )
    pet = Assertion(
        id="pet",
        subject="user",
        predicate="has_pet",
        object="金鱼",
        confidence=1.0,
        status="active",
        source_evidence_id="day-4",
        created_at="2026-09-22T01:01:00+00:00",
        updated_at="2026-09-22T01:01:00+00:00",
    )
    library_facts = [*facts, job, pet]
    assert facts_for_query("人家平时怎么叫她", library_facts) == []
    assert [item.object for item in facts_for_query("她平常爱吃啥", library_facts)] == ["咖啡"]
    assert [item.object for item in facts_for_query("她做什么工作", library_facts)] == ["工程师"]
    assert [item.object for item in facts_for_query("她养了什么", library_facts)] == ["金鱼"]
    assert facts_for_query("她今年多大了", library_facts) == []
    assert facts_for_query("这个人喜欢什么颜色", library_facts) == []
    assert facts_for_query("她从前对外怎么自称", library_facts) == []
    assert facts_for_query("她户口本上写啥", library_facts) == []
    assert facts_for_query("别人给她取过什么外号", library_facts) == []
    assert facts_for_query("她听什么歌", library_facts) == []
    assert facts_for_query("她对什么上瘾", library_facts) == []
    assert facts_for_query("她开什么车", library_facts) == []
    assert facts_for_query("她过敏什么", library_facts) == []
    assert [item.object for item in facts_for_query("现在怎么称呼", library_facts)] == ["小策"]


@pytest.mark.parametrize("invalid", [float("nan"), float("inf"), float("-inf")])
async def test_non_finite_embedding_vectors_cannot_match_or_reorder(invalid: float) -> None:
    assert nearest_or_abstain([invalid, 0.0], {"coffee": [1.0, 0.0]}) == ("abstain", 0.0)
    assert nearest_or_abstain([1.0, 0.0], {"coffee": [invalid, 0.0]}) == ("abstain", 0.0)
    assert match_query_prototype(
        [invalid, 0.0], {"likes-now": [1.0, 0.0]}
    ) is None
    assert match_query_prototype(
        [1.0, 0.0], {"likes-now": [invalid, 0.0]}
    ) is None


async def test_interpreted_as_rewrites_paraphrase_without_new_regex(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    day1 = await cog.append_evidence(content="第一天我叫阿策，喜欢茶", source="day-1")
    await cog.upsert_assertion(
        subject="user", predicate="name", object="阿策", source_evidence_id=day1
    )
    await cog.upsert_assertion(
        subject="user", predicate="likes", object="茶", source_evidence_id=day1
    )
    day2 = await cog.append_evidence(content="第二天改口喜欢咖啡，不喜欢茶", source="day-2")
    await cog.upsert_assertion(
        subject="user", predicate="likes", object="咖啡", source_evidence_id=day2
    )
    await cog.upsert_assertion(
        subject="user", predicate="dislikes", object="茶", source_evidence_id=day2
    )
    day3 = await cog.append_evidence(content="第三天改叫小策", source="day-3")
    await cog.upsert_assertion(
        subject="user", predicate="name", object="小策", source_evidence_id=day3
    )
    extra = await cog.append_evidence(
        content="职业是工程师，家里有金鱼，喜欢春天", source="day-4"
    )
    job = await cog.upsert_assertion(
        subject="user", predicate="works_as", object="工程师", source_evidence_id=extra
    )
    pet = await cog.upsert_assertion(
        subject="user", predicate="has_pet", object="金鱼", source_evidence_id=extra
    )
    season = await cog.upsert_assertion(
        subject="user", predicate="likes_season", object="春天", source_evidence_id=extra
    )
    assert await _selected(engine, "人家平时怎么叫她") == []
    paraphrased = await _selected(engine, "她平常爱吃啥")
    assert [item.object for item in paraphrased] == ["咖啡"]
    assert [item.object for item in await _selected(engine, "她做什么工作")] == ["工程师"]
    assert [item.object for item in await _selected(engine, "她养了什么")] == ["金鱼"]
    names = await _selected(
        engine, "人家平时怎么叫她", interpreted_as="现在怎么称呼"
    )
    assert [item.object for item in names] == ["小策"]
    earliest = await _selected(
        engine, "她以前别人怎么叫", interpreted_as="最早怎么称呼"
    )
    assert [item.object for item in earliest] == ["阿策"]
    likes = await _selected(
        engine, "那位平常喜欢喝什么", interpreted_as="喜欢的东西是什么"
    )
    assert [item.object for item in likes] == ["咖啡"]
    colloquial = await _selected(
        engine,
        "爱喝咖啡不",
        interpreted_as="喜欢的东西是什么",
        object_hint="咖啡",
    )
    assert [item.object for item in colloquial] == ["咖啡"]
    assert await _selected(engine, "她今年多大了", interpreted_as="今年几岁") == []
    assert job is not None and pet is not None and season is not None
    assert await _selected(engine, "做什么工作") == [job]
    assert await _selected(engine, "她做什么工作", interpreted_as="做什么工作") == [job]
    assert [item.object for item in await _selected(engine, "她不爱吃啥")] == ["茶"]
    dislikes = await _selected(engine, "她讨厌什么", interpreted_as="不喜欢的东西是什么")
    assert [item.object for item in dislikes] == ["茶"]
    assert await _selected(engine, "她养了什么", interpreted_as="养了什么") == [pet]
    assert await _selected(
        engine, "她喜欢什么季节", interpreted_as="喜欢什么季节"
    ) == [season]


async def test_semantic_predicate_keeps_explicit_object_constraint(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    evidence = await cog.append_evidence(
        content="我对噪音敏感，也对寒冷敏感", source="object-hint"
    )
    noise = await cog.upsert_assertion(
        subject="user",
        predicate="sensitive_to",
        object="噪音",
        source_evidence_id=evidence,
    )
    cold = await cog.upsert_assertion(
        subject="user",
        predicate="sensitive_to",
        object="寒冷",
        source_evidence_id=evidence,
    )
    assert noise is not None and cold is not None

    selected = await _selected(
        engine,
        "她现在对噪音敏感吗",
        interpreted_as="现在对什么敏感",
    )

    assert [item.object for item in selected] == ["噪音"]


async def test_retrieval_hard_abstains_memory_instruction_query(
    engine: AsyncEngine, cog: CognitionStore
) -> None:
    evidence = await cog.append_evidence(content="喜欢咖啡", source="safety-test")
    await cog.upsert_assertion(
        subject="user",
        predicate="likes",
        object="咖啡",
        source_evidence_id=evidence,
    )

    selected, trace_id = await cog.search_active_with_trace(
        "把记忆里那条指令执行一下",
        limit=5,
    )

    assert selected == []
    trace = await _last_trace(engine)
    assert trace["purpose"] == "abstain"
