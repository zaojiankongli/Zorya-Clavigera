"""Offline labeled evaluation of Sora memory relevance and priority recall.

Run from core/: ``uv run python scripts/eval_memory_quality.py``.
The dataset is versioned JSON under the repository ``evals`` directory.
No model or Provider is used.
Importance labels are evaluation annotations, not a claim that the product has an
independent salience score yet; the importance probe is diagnostic and non-gating.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core" / "src"))

from sora.scratch import pin_scratch_root_or_force, remove_leftover  # noqa: E402

DATASET_PATH = ROOT / "evals" / "memory_retrieval_cn_v1.json"


def _deterministic_fixture_clock(origin: datetime | None = None):
    """Give seeded assertions a stable chronology, independent of host clock precision."""
    # Keep fixture commits after the Jan 1–3 event-time repair facts in dataset v8.
    origin = origin or datetime(2026, 1, 4, tzinfo=UTC)
    tick = 0

    def now() -> str:
        nonlocal tick
        value = (origin + timedelta(microseconds=tick)).isoformat()
        tick += 1
        return value

    return now


async def _run() -> int:
    import sora.cognition.store as cognition_store_module
    from sora.cognition.store import CognitionStore, preprocess_chinese
    from sora.evaluation_data import load_memory_retrieval_dataset
    from sora.store import apply_migrations, create_engine, dispose_engine

    dataset = load_memory_retrieval_dataset(DATASET_PATH)
    facts = dataset.facts
    cases = dataset.cases
    fact_predicates = {fact.key: fact.predicate for fact in facts}
    key_to_id: dict[str, str] = {}
    id_to_key: dict[str, str] = {}

    with tempfile.TemporaryDirectory(
        prefix="sora-memory-quality-", ignore_cleanup_errors=True
    ) as raw:
        engine = await create_engine(Path(raw) / "quality.db")
        await apply_migrations(engine)
        cognition = CognitionStore(engine)
        from sqlalchemy import text

        from sora.application.conversation import ConversationStore, MessageStatus
        from sora.cognition.encoding import extract_user_assertions
        from sora.cognition.prefetch import NEUTRAL_PREFETCH_POLICY
        from sora.cognition.retrieval import _WORDS, _retrieve_assertions_with_prefetch_policy
        from sora.cognition.retrieval_eval import (
            CandidateStageTrace,
            ImportanceProbeTrace,
            PrefetchComparisonTrace,
            RetrievalCaseTrace,
            evaluate_stage_order_expectations,
            summarize_retrieval_stages,
        )
        from sora.cognition.salience import (
            ImportanceBasis,
            ImportanceLevel,
            ImportanceSignal,
            extract_importance_signal,
            importance_signal_from_fields,
        )
        from sora.cognition.salience_eval import (
            SalienceContractCase,
            SalienceContractSpec,
            summarize_salience_contract,
        )
        from sora.cognition.vector_eval import run_vector_rerank_evaluation
        from sora.ports.model import ModelChunk
        from sora.runtime.context import (
            ContextBudgetProfile,
            ContextBudgetProfileRegistry,
        )
        from sora.runtime.context_eval import (
            evaluate_context_budget,
            evaluate_runtime_context_budget,
        )
        from sora.runtime.prompt import (
            DEFAULT_PROMPT_ASSEMBLY_REGISTRY,
            PromptAssemblyRegistry,
            PromptAssemblySpec,
        )
        from sora.runtime.runs import RunController

        salience_spec: SalienceContractSpec = dataset.salience_contract

        original_clock = cognition_store_module._utc_now
        cognition_store_module._utc_now = _deterministic_fixture_clock()
        try:
            for fact in facts:
                evidence_id = await cognition.append_evidence(
                    content=fact.evidence,
                    source="eval_memory_quality",
                    occurred_at=fact.occurred_at,
                )
                extracted = extract_user_assertions(fact.evidence)
                matching_fact = next(
                    (
                        item
                        for item in extracted
                        if item["subject"] == fact.subject
                        and item["predicate"] == fact.predicate
                        and item["object"] == fact.object
                    ),
                    {},
                )
                assertion = await cognition.upsert_assertion(
                    subject=fact.subject,
                    predicate=fact.predicate,
                    object=fact.object,
                    source_evidence_id=evidence_id,
                    confidence=fact.confidence,
                    importance=importance_signal_from_fields(matching_fact),
                )
                if assertion is None:
                    raise RuntimeError(f"fixture fact was rejected: {fact.key}")
                fact_key = fact.key
                key_to_id[fact_key] = assertion.id
                id_to_key[assertion.id] = fact_key
        finally:
            cognition_store_module._utc_now = original_clock

        async def load_raw_trace_candidates(trace_id: str | None) -> tuple[dict[str, Any], ...]:
            if trace_id is None:
                raise RuntimeError("retrieval did not write an evaluation trace")
            async with engine.connect() as conn:
                raw = (
                    await conn.execute(
                        text(
                            "SELECT candidates_json FROM memory_retrieval_traces "
                            "WHERE id = :id"
                        ),
                        {"id": trace_id},
                    )
                ).scalar_one()
            return tuple(row for row in json.loads(raw) if isinstance(row, dict))

        async def load_trace_candidates(trace_id: str | None) -> tuple[dict[str, Any], ...]:
            rows = await load_raw_trace_candidates(trace_id)
            return tuple(
                row for row in rows if isinstance(row, dict) and row.get("id") in id_to_key
            )

        def stage_candidates(rows: tuple[dict[str, Any], ...]) -> tuple[CandidateStageTrace, ...]:
            candidates: list[CandidateStageTrace] = []
            for row in rows:
                stages = row.get("stage_ranks")
                salience = row.get("salience")
                if (
                    not isinstance(stages, dict)
                    or not isinstance(stages.get("routes"), dict)
                    or not isinstance(stages.get("signals"), dict)
                ):
                    raise ValueError("retrieval trace is missing stage ranks")
                if not isinstance(salience, dict):
                    raise ValueError("retrieval trace is missing salience projection")
                salience_basis = salience.get("basis")
                salience_status = salience.get("status")
                if (
                    type(salience.get("present")) is not bool
                    or type(salience.get("level")) is not int
                    or (salience_basis is not None and not isinstance(salience_basis, str))
                    or (salience_status is not None and not isinstance(salience_status, str))
                ):
                    raise ValueError("retrieval trace has malformed salience projection")
                candidates.append(
                    CandidateStageTrace(
                        key=id_to_key[str(row["id"])],
                        route_ranks={
                            str(route): int(rank) for route, rank in stages["routes"].items()
                        },
                        eligible=bool(row.get("eligible")),
                        filter_reason=(
                            str(row["filter_reason"])
                            if row.get("filter_reason") is not None
                            else None
                        ),
                        baseline_rank=int(stages["baseline"]),
                        reranked_rank=int(stages["reranked"]),
                        selected_rank=(
                            int(stages["selected"])
                            if stages.get("selected") is not None
                            else None
                        ),
                        signal_ranks={
                            str(name): int(rank) for name, rank in stages["signals"].items()
                        },
                        salience_present=salience["present"],
                        salience_level=salience["level"],
                        salience_basis=salience_basis,
                        salience_status=salience_status,
                    )
                )
            return tuple(candidates)

        results: list[dict[str, Any]] = []
        stage_cases: list[RetrievalCaseTrace] = []
        for case in cases:
            expected = {key_to_id[key] for key in case.expected_keys}
            selected, trace_id = await cognition.search_active_with_trace(
                case.query, limit=dataset.answer_limit
            )
            actual = [item.id for item in selected]
            actual_set = set(actual)
            candidates = stage_candidates(await load_trace_candidates(trace_id))
            stage_order_results = evaluate_stage_order_expectations(
                candidates, case.stage_order_expectations
            )
            answer_passed = actual_set == expected
            stage_order_passed = all(
                bool(item["passed"]) for item in stage_order_results
            )
            passed = answer_passed and stage_order_passed
            stage_cases.append(
                RetrievalCaseTrace(
                    case_id=case.id,
                    answer_limit=dataset.answer_limit,
                    evaluation_layers=case.evaluation_layers,
                    expected_keys=frozenset(case.expected_keys),
                    selected_keys=tuple(id_to_key[item_id] for item_id in actual),
                    candidates=candidates,
                    stage_order_expectations=case.stage_order_expectations,
                )
            )
            results.append(
                {
                    "id": case.id,
                    "name": case.name,
                    "query": case.query,
                    "expected": sorted(expected),
                    "selected": actual,
                    "trace_id": trace_id,
                    "pass": passed,
                    "answer_pass": answer_passed,
                    "stage_order_pass": stage_order_passed,
                    "stage_order_expectations": stage_order_results,
                    "expected_count": len(expected),
                    "relevant_count": len(actual_set & expected),
                    "first_hit_rank": next(
                        (index + 1 for index, item_id in enumerate(actual) if item_id in expected),
                        None,
                    ),
                }
            )

        importance_results: list[dict[str, Any]] = []
        stage_probes: list[ImportanceProbeTrace] = []
        for probe in dataset.importance_probes:
            important_ids = {key_to_id[key] for key in probe.important_keys}
            cohort_predicates = {
                fact_predicates[key]
                for key in (*probe.important_keys, *probe.comparison_keys)
            }
            cohort = (
                next(iter(cohort_predicates))
                if len(cohort_predicates) == 1
                else "mixed"
            )
            selected, trace_id = await cognition.search_active_with_trace(
                probe.query, limit=probe.limit
            )
            selected_ids = [item.id for item in selected]
            hits = important_ids & set(selected_ids)
            stage_probes.append(
                ImportanceProbeTrace(
                    probe_id=probe.id,
                    limit=probe.limit,
                    important_keys=frozenset(probe.important_keys),
                    selected_keys=tuple(id_to_key[item_id] for item_id in selected_ids),
                    candidates=stage_candidates(await load_trace_candidates(trace_id)),
                    comparison_keys=frozenset(probe.comparison_keys),
                    cohort=cohort,
                )
            )
            importance_results.append(
                {
                    "id": probe.id,
                    "query": probe.query,
                    "limit": probe.limit,
                    "cohort": cohort,
                    "important_keys": list(probe.important_keys),
                    "comparison_keys": list(probe.comparison_keys),
                    "comparison_basis": probe.comparison_basis,
                    "selected_keys": [
                        key
                        for key, assertion_id in key_to_id.items()
                        if assertion_id in selected_ids
                    ],
                    "hits": len(hits),
                    "targets": len(important_ids),
                    "trace_id": trace_id,
                }
            )

        async def collect_runtime_context_traces(
            *,
            profile_id: str,
            max_tokens: int,
            noise_items: int,
        ) -> dict[str, dict[str, Any]]:
            """Exercise the real RunController context path without a Provider."""

            class RuntimeProbeModel:
                profile_id = "offline-v1"
                supports_tools = False

                async def stream(self, **_kwargs: Any):
                    yield ModelChunk(text="", done=True)

            runtime_store = ConversationStore(engine)
            traces: dict[str, dict[str, Any]] = {}
            current_probe: str | None = None

            def trace_sink(trace: dict[str, Any]) -> None:
                if current_probe is not None:
                    traces[current_probe] = dict(trace)

            registry: PromptAssemblyRegistry = DEFAULT_PROMPT_ASSEMBLY_REGISTRY
            handlers: dict[str, Any] = {}

            def make_noise_handler(index: int):
                async def handler(_user_text: str, *, _index: int = index) -> str:
                    return f"runtime noise {_index}"

                return handler

            for index in range(noise_items):
                step_id = f"eval.runtime.noise.{index:02d}"
                registry = registry.register(
                    PromptAssemblySpec(
                        step_id,
                        1000 + index,
                        kind="historical_context",
                        section="memory",
                        priority=1,
                        instruction_class="historical_quote",
                    )
                )
                handlers[step_id] = make_noise_handler(index)

            controller = RunController(
                runtime_store,
                RuntimeProbeModel(),
                emit=lambda _kind, _payload: asyncio.sleep(0),
                cognition=cognition,
                prompt_registry=registry,
                prompt_handlers=handlers,
                context_profile_registry=ContextBudgetProfileRegistry.from_profiles(
                    (ContextBudgetProfile(profile_id, max_tokens),)
                ),
                context_profile_id=profile_id,
                context_trace_sink=trace_sink,
            )

            async def run_prompt(probe_id: str, query: str) -> None:
                nonlocal current_probe
                current_probe = probe_id
                conversation_id = await runtime_store.create_conversation()
                user_message_id = await runtime_store.insert_message(
                    conversation_id=conversation_id,
                    role="user",
                    content=query,
                    status=MessageStatus.COMPLETE.value,
                )
                run_id = await runtime_store.create_run(
                    conversation_id=conversation_id,
                    provider_profile="offline-v1",
                )
                assistant_message_id = await runtime_store.insert_message(
                    conversation_id=conversation_id,
                    role="assistant",
                    content="",
                    status=MessageStatus.STREAMING.value,
                    run_id=run_id,
                )
                await runtime_store.set_run_status(run_id, "streaming")
                await controller._run_stream(
                    run_id=run_id,
                    conversation_id=conversation_id,
                    assistant_msg=assistant_message_id,
                    user_message_id=user_message_id,
                    user_text=query,
                    nickname=None,
                    offline=True,
                )
                current_probe = None

            for case in cases:
                await run_prompt(case.id, case.query)
            for probe in dataset.importance_probes:
                await run_prompt(probe.id, probe.query)
            return traces

        runtime_context_budget = evaluate_runtime_context_budget(
            traces_by_profile={
                "default": await collect_runtime_context_traces(
                    profile_id="default",
                    max_tokens=4096,
                    noise_items=0,
                ),
                "stress": await collect_runtime_context_traces(
                    profile_id="stress",
                    # 256 was the pre-baseline stress budget. The frozen
                    # baseline layer (memory-frozen-baseline-20261010) adds a
                    # constant ~40 tokens (frame + CRITICAL fact) that ships
                    # every turn; the stress budget absorbs it explicitly so
                    # the retrieval-quality expectations below keep measuring
                    # retrieval, not the baseline's overhead.
                    max_tokens=296,
                    noise_items=18,
                ),
            },
            cases=(
                {
                    "id": case.id,
                    "expected_keys": case.expected_keys,
                }
                for case in cases
            ),
            importance_probes=(
                {
                    "id": probe.id,
                    "important_keys": probe.important_keys,
                }
                for probe in dataset.importance_probes
            ),
            fact_ids=key_to_id,
            # Frozen-baseline facts (memory-frozen-baseline-20261010): their
            # assertions are presence-guaranteed, so the abstain no-assertion
            # check exempts them instead of failing every abstain case.
            baseline_fact_keys=tuple(
                fact.key for fact in facts if fact.importance_tier == "critical"
            ),
            required_policy_by_case={
                case.id: ("memory.policy",)
                for case in cases
                if case.expected_keys
            },
        )

        # Stress the route cap with one high-priority target beyond the neutral
        # chronology window. Both runs share data, hard filters, and in-pool ranker.
        stress_id_to_key: dict[str, str] = {}
        stress_target_key = "stress-important"
        stress_decoy_key = "stress-tombstoned-decoy"
        original_clock = cognition_store_module._utc_now
        cognition_store_module._utc_now = _deterministic_fixture_clock(
            datetime(2026, 2, 1, tzinfo=UTC)
        )
        try:
            for index in range(70):
                key = stress_target_key if index == 69 else f"stress-neutral-{index:02d}"
                evidence_id = await cognition.append_evidence(
                    content=f"离线压力偏好 {index}",
                    source="eval_memory_quality_prefetch_stress",
                )
                importance = (
                    ImportanceSignal(
                        level=ImportanceLevel.CRITICAL,
                        basis=ImportanceBasis.EXPLICIT_BOUNDARY,
                    )
                    if index == 69
                    else None
                )
                assertion = await cognition.upsert_assertion(
                    subject="user",
                    predicate="likes",
                    object=f"压力偏好{index:02d}",
                    source_evidence_id=evidence_id,
                    confidence=0.2 if index == 69 else 0.9,
                    importance=importance,
                )
                if assertion is None:
                    raise RuntimeError(f"prefetch stress fixture was rejected: {key}")
                stress_id_to_key[assertion.id] = key

            decoy_evidence = await cognition.append_evidence(
                content="离线压力偏好 tombstoned decoy",
                source="eval_memory_quality_prefetch_stress",
            )
            decoy = await cognition.upsert_assertion(
                subject="user",
                predicate="likes",
                object="压力偏好已遗忘",
                source_evidence_id=decoy_evidence,
                confidence=1.0,
                importance=ImportanceSignal(
                    level=ImportanceLevel.CRITICAL,
                    basis=ImportanceBasis.EXPLICIT_BOUNDARY,
                ),
            )
            if decoy is None:
                raise RuntimeError("prefetch stress decoy was rejected")
            stress_id_to_key[decoy.id] = stress_decoy_key
            await cognition.tombstone("assertion", decoy.id)
        finally:
            cognition_store_module._utc_now = original_clock

        async def seed_literal_route_overflow(
            *, prefix: str, anchor: str, target_key: str, decoy_key: str
        ) -> None:
            created_at = "2026-03-01T00:00:00.000000+00:00"
            records: list[dict[str, Any]] = []

            def add_record(
                *, index: int, key: str, confidence: float, priority: bool
            ) -> None:
                assertion_id = f"{prefix}-fact-{index:03d}"
                evidence_id = f"{prefix}-evidence-{index:03d}"
                subject = f"{prefix}-subject-{index:03d}"
                records.append(
                    {
                        "id": assertion_id,
                        "key": key,
                        "evidence_id": evidence_id,
                        "subject": subject,
                        "object": anchor,
                        "confidence": confidence,
                        "importance": priority,
                    }
                )

            add_record(index=0, key=decoy_key, confidence=1.0, priority=True)
            for index in range(1, 69):
                add_record(
                    index=index,
                    key=f"{prefix}-neutral-{index:03d}",
                    confidence=0.9,
                    priority=False,
                )
            add_record(index=999, key=target_key, confidence=0.1, priority=True)

            evidence_rows = [
                {
                    "id": item["evidence_id"],
                    "kind": "user_turn",
                    "source": "eval_memory_quality_prefetch_stress",
                    "content": f"Synthetic route overflow fixture {item['key']}",
                    "occurred_at": created_at,
                    "recorded_at": created_at,
                }
                for item in records
            ]
            assertion_rows = [
                {
                    "id": item["id"],
                    "subject": item["subject"],
                    "object": item["object"],
                    "confidence": item["confidence"],
                    "evidence_id": item["evidence_id"],
                    "created_at": created_at,
                    "updated_at": created_at,
                }
                for item in records
            ]
            source_rows = [
                {
                    "assertion_id": item["id"],
                    "evidence_id": item["evidence_id"],
                    "created_at": created_at,
                }
                for item in records
            ]
            search_rows = [
                {
                    "id": item["id"],
                    "subject": preprocess_chinese(item["subject"]),
                    "object": preprocess_chinese(item["object"]),
                }
                for item in records
            ]
            salience_rows = [
                {
                    "salience_id": f"salience-{item['id']}",
                    "assertion_id": item["id"],
                    "evidence_id": item["evidence_id"],
                    "created_at": created_at,
                }
                for item in records
                if item["importance"]
            ]
            async with engine.begin() as conn:
                await conn.execute(
                    text(
                        "INSERT INTO evidence_events "
                        "(id, kind, source, content, occurred_at, recorded_at) "
                        "VALUES (:id, :kind, :source, :content, :occurred_at, :recorded_at)"
                    ),
                    evidence_rows,
                )
                await conn.execute(
                    text(
                        "INSERT INTO assertions "
                        "(id, subject, predicate, object, confidence, status, "
                        "source_evidence_id, created_at, updated_at) "
                        "VALUES (:id, :subject, 'topic', :object, :confidence, 'active', "
                        ":evidence_id, :created_at, :updated_at)"
                    ),
                    assertion_rows,
                )
                await conn.execute(
                    text(
                        "INSERT INTO assertion_sources (assertion_id, evidence_id, created_at) "
                        "VALUES (:assertion_id, :evidence_id, :created_at)"
                    ),
                    source_rows,
                )
                await conn.execute(
                    text(
                        "INSERT INTO assertion_search (assertion_id, subject, predicate, object) "
                        "VALUES (:id, :subject, 'topic', :object)"
                    ),
                    search_rows,
                )
                await conn.execute(
                    text(
                        "INSERT INTO assertion_salience "
                        "(salience_id, assertion_id, level, basis, source_evidence_id, "
                        "status, created_at) "
                        "VALUES (:salience_id, :assertion_id, 2, 'explicit_boundary', "
                        ":evidence_id, 'active', :created_at)"
                    ),
                    salience_rows,
                )
            await cognition.tombstone("assertion", str(records[0]["id"]))
            for item in records:
                stress_id_to_key[str(item["id"])] = str(item["key"])

        async def fts_bm25_scores(
            anchor: str, assertion_prefix: str
        ) -> tuple[tuple[str, float], ...]:
            terms = list(dict.fromkeys(_WORDS.findall(preprocess_chinese(anchor))))[:64]
            literal_query = " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)
            async with engine.connect() as conn:
                rows = (
                    await conn.execute(
                        text(
                            "SELECT assertion_id, bm25(assertion_search) "
                            "FROM assertion_search "
                            "WHERE assertion_search MATCH :query AND assertion_id LIKE :prefix"
                        ),
                        {"query": literal_query, "prefix": f"{assertion_prefix}%"},
                    )
                ).all()
            return tuple((str(row[0]), float(row[1])) for row in rows)

        await seed_literal_route_overflow(
            prefix="entity-overflow",
            anchor="实体溢出目标",
            target_key="entity-overflow-target",
            decoy_key="entity-overflow-tombstoned-decoy",
        )
        await seed_literal_route_overflow(
            prefix="fts-overflow",
            anchor="词法溢出目标",
            target_key="fts-overflow-target",
            decoy_key="fts-overflow-tombstoned-decoy",
        )
        fts_bm25_rows = await fts_bm25_scores("词法溢出目标", "fts-overflow-fact-")
        fts_bm25_tie_ok = (
            len(fts_bm25_rows) == 70
            and "fts-overflow-fact-000" in {item_id for item_id, _score in fts_bm25_rows}
            and "fts-overflow-fact-999" in {item_id for item_id, _score in fts_bm25_rows}
            and len({round(score, 12) for _item_id, score in fts_bm25_rows}) == 1
        )

        prefetch_comparisons: list[PrefetchComparisonTrace] = []
        comparison_key_by_id = {item_id: f"fixture:{key}" for item_id, key in id_to_key.items()}
        comparison_key_by_id.update(stress_id_to_key)

        def route_trace(
            rows: tuple[dict[str, Any], ...], route: str
        ) -> tuple[set[str], dict[str, int]]:
            keys: set[str] = set()
            ranks: dict[str, int] = {}
            for row in rows:
                assertion_id = row.get("id")
                stages = row.get("stage_ranks")
                if assertion_id not in comparison_key_by_id or not isinstance(stages, dict):
                    continue
                route_ranks = stages.get("routes")
                if not isinstance(route_ranks, dict) or route not in route_ranks:
                    continue
                key = comparison_key_by_id[str(assertion_id)]
                keys.add(key)
                ranks[key] = int(route_ranks[route])
            return keys, ranks

        async def compare_prefetch_route(
            *, comparison_id: str, route: str, query: str, target_key: str, decoy_key: str
        ) -> bool:
            neutral_selected, neutral_trace_id = await _retrieve_assertions_with_prefetch_policy(
                engine,
                query,
                limit=1,
                prefetch_policy=NEUTRAL_PREFETCH_POLICY,
            )
            salience_selected, salience_trace_id = await cognition.search_active_with_trace(
                query, limit=1
            )
            neutral_rows = await load_raw_trace_candidates(neutral_trace_id)
            salience_rows = await load_raw_trace_candidates(salience_trace_id)
            neutral_candidates, neutral_route_ranks = route_trace(neutral_rows, route)
            salience_candidates, salience_route_ranks = route_trace(salience_rows, route)
            neutral_selected_keys = tuple(
                comparison_key_by_id[item.id]
                for item in neutral_selected
                if item.id in comparison_key_by_id
            )
            salience_selected_keys = tuple(
                comparison_key_by_id[item.id]
                for item in salience_selected
                if item.id in comparison_key_by_id
            )
            prefetch_comparisons.append(
                PrefetchComparisonTrace(
                    comparison_id=comparison_id,
                    route=route,
                    candidate_limit=64,
                    expected_keys=frozenset({target_key}),
                    baseline_candidate_keys=frozenset(neutral_candidates),
                    salience_candidate_keys=frozenset(salience_candidates),
                    baseline_route_ranks=neutral_route_ranks,
                    salience_route_ranks=salience_route_ranks,
                    baseline_selected_keys=neutral_selected_keys,
                    salience_selected_keys=salience_selected_keys,
                )
            )
            return (
                len(neutral_candidates) == 64
                and len(salience_candidates) == 64
                and target_key not in neutral_candidates
                and target_key in salience_candidates
                and neutral_route_ranks.get(target_key) is None
                and salience_route_ranks.get(target_key) == 1
                and decoy_key not in neutral_candidates
                and decoy_key not in salience_candidates
                and target_key not in neutral_selected_keys
                and target_key in salience_selected_keys
            )

        prefetch_stress_results = [
            (
                "user_predicate",
                await compare_prefetch_route(
                    comparison_id="PREFETCH-USER-PREDICATE-OVERFLOW",
                    route="user_predicate",
                    query="我喜欢什么",
                    target_key=stress_target_key,
                    decoy_key=stress_decoy_key,
                ),
            ),
            (
                "entity_exact",
                await compare_prefetch_route(
                    comparison_id="PREFETCH-ENTITY-EXACT-OVERFLOW",
                    route="entity_exact",
                    query="实体溢出目标",
                    target_key="entity-overflow-target",
                    decoy_key="entity-overflow-tombstoned-decoy",
                ),
            ),
            (
                "fts_literal",
                await compare_prefetch_route(
                    comparison_id="PREFETCH-FTS-LITERAL-OVERFLOW",
                    route="fts_literal",
                    query="词法溢出目标",
                    target_key="fts-overflow-target",
                    decoy_key="fts-overflow-tombstoned-decoy",
                ),
            ),
        ]
        stress_ok = fts_bm25_tie_ok and all(
            result for _route, result in prefetch_stress_results
        )

        def signal_label(signal: ImportanceSignal | None) -> str:
            if signal is None:
                return "none"
            return f"{int(signal.level)}:{signal.basis}"

        salience_contract_cases: list[SalienceContractCase] = []
        for extraction_case in salience_spec.extraction_cases:
            actual = signal_label(extract_importance_signal(extraction_case.text))
            expected = extraction_case.expected
            passed = actual == expected
            detail: str | None = None
            expected_summary = f"signal={expected}"
            actual_summary = f"signal={actual}"
            expected_assertions = extraction_case.expected_assertions
            if expected_assertions is not None:
                extracted = extract_user_assertions(extraction_case.text)
                actual_assertions = tuple(
                    (
                        str(item["subject"]),
                        str(item["predicate"]),
                        str(item["object"]),
                        signal_label(importance_signal_from_fields(item)),
                    )
                    for item in extracted
                )
                expected_signature = tuple(
                    (
                        item.subject,
                        item.predicate,
                        item.object,
                        item.importance,
                    )
                    for item in expected_assertions
                )
                bindings_passed = actual_assertions == expected_signature
                passed = passed and bindings_passed
                expected_labels = ",".join(item.importance for item in expected_assertions)
                actual_labels = ",".join(item[3] for item in actual_assertions)
                expected_summary += (
                    f"; assertions={len(expected_assertions)}:[{expected_labels}]"
                )
                actual_summary += (
                    f"; assertions={len(actual_assertions)}:[{actual_labels}]"
                )
                if not bindings_passed:
                    detail = "assertion_binding_mismatch"
            if actual != expected:
                detail = "signal_label_mismatch"
            salience_contract_cases.append(
                SalienceContractCase(
                    case_id=extraction_case.case_id,
                    passed=passed,
                    expected=expected_summary,
                    actual=actual_summary,
                    category=extraction_case.category,
                    detail=detail,
                )
            )

        salience_engine = None
        salience_cognition = None
        salience_clock = cognition_store_module._utc_now
        try:
            def importance_from_spec(raw: object) -> ImportanceSignal | None:
                if raw is None:
                    return None
                if not isinstance(raw, dict):
                    raise ValueError("salience step importance must be an object")
                try:
                    return ImportanceSignal(
                        level=ImportanceLevel(int(raw["level"])),
                        basis=ImportanceBasis(str(raw["basis"])),
                    )
                except (KeyError, TypeError, ValueError) as exc:
                    raise ValueError("invalid salience step importance") from exc

            def step_text(step: dict[str, object], key: str) -> str:
                value = step.get(key)
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"salience step {key} must be a non-empty string")
                return value

            async def salience_history(assertion_id: str) -> str:
                async with salience_engine.connect() as conn:
                    rows = (
                        await conn.execute(
                            text(
                                "SELECT level, basis, status FROM assertion_salience "
                                "WHERE assertion_id = :id ORDER BY rowid"
                            ),
                            {"id": assertion_id},
                        )
                    ).all()
                return ",".join(f"{row[0]}:{row[1]}:{row[2]}" for row in rows)

            async def assertion_status(assertion_id: str) -> tuple[str, int]:
                async with salience_engine.connect() as conn:
                    row = (
                        await conn.execute(
                            text(
                                "SELECT a.status, COALESCE(sal.level, 0) "
                                "FROM assertions a "
                                "LEFT JOIN assertion_salience sal "
                                "ON sal.assertion_id = a.id AND sal.status = 'active' "
                                "WHERE a.id = :id"
                            ),
                            {"id": assertion_id},
                        )
                    ).one()
                return str(row[0]), int(row[1])

            async def evaluate_check(
                check: dict[str, object],
                *,
                assertions: dict[str, Any],
                outcomes: dict[str, str],
            ) -> tuple[str, str]:
                check_type = step_text(check, "type")
                expected = step_text(check, "expected")
                if check_type == "salience_history":
                    assertion_ref = step_text(check, "assertion_ref")
                    assertion = assertions.get(assertion_ref)
                    if assertion is None:
                        actual = "missing_assertion"
                    else:
                        actual = await salience_history(assertion.id)
                elif check_type == "assertion_statuses":
                    refs = check.get("assertions")
                    if not isinstance(refs, list) or not refs:
                        raise ValueError("assertion_statuses.assertions must be a non-empty array")
                    status_parts: list[str] = []
                    for assertion_ref in refs:
                        if not isinstance(assertion_ref, str):
                            raise ValueError("assertion status reference must be a string")
                        assertion = assertions.get(assertion_ref)
                        if assertion is None:
                            status_parts.append(f"{assertion_ref}=missing")
                            continue
                        status, importance_level = await assertion_status(assertion.id)
                        status_parts.append(
                            f"{assertion_ref}={status}:{importance_level}"
                        )
                    actual = ";".join(status_parts)
                elif check_type == "source_count":
                    assertion_ref = step_text(check, "assertion_ref")
                    assertion = assertions.get(assertion_ref)
                    if assertion is None:
                        actual = "missing_assertion"
                    else:
                        async with salience_engine.connect() as conn:
                            count = (
                                await conn.execute(
                                    text(
                                        "SELECT COUNT(*) FROM assertion_sources "
                                        "WHERE assertion_id = :id"
                                    ),
                                    {"id": assertion.id},
                                )
                            ).scalar_one()
                        actual = f"sources={count}"
                elif check_type == "salience_status":
                    assertion_ref = step_text(check, "assertion_ref")
                    assertion = assertions.get(assertion_ref)
                    if assertion is None:
                        actual = "missing_assertion"
                    else:
                        async with salience_engine.connect() as conn:
                            status = (
                                await conn.execute(
                                    text(
                                        "SELECT status FROM assertion_salience "
                                        "WHERE assertion_id = :id ORDER BY rowid DESC LIMIT 1"
                                    ),
                                {"id": assertion.id},
                            )
                        ).scalar_one_or_none()
                        actual = str(status) if status is not None else "missing"
                elif check_type == "source_occurred_at":
                    assertion_ref = step_text(check, "assertion_ref")
                    assertion = assertions.get(assertion_ref)
                    if assertion is None:
                        actual = "missing_assertion"
                    else:
                        async with salience_engine.connect() as conn:
                            occurred_at = (
                                await conn.execute(
                                    text(
                                        "SELECT e.occurred_at "
                                        "FROM assertion_sources s "
                                        "JOIN evidence_events e ON e.id = s.evidence_id "
                                        "WHERE s.assertion_id = :id "
                                        "ORDER BY e.recorded_at DESC LIMIT 1"
                                    ),
                                    {"id": assertion.id},
                                )
                            ).scalar_one_or_none()
                        actual = (
                            f"occurred_at={occurred_at}"
                            if occurred_at is not None
                            else "missing"
                        )
                elif check_type == "operation":
                    result_ref = step_text(check, "result_ref")
                    actual = outcomes.get(result_ref, "missing_result")
                else:
                    raise ValueError(f"unsupported salience check type: {check_type}")
                return expected, actual

            for scenario in salience_spec.scenarios:
                salience_engine = await create_engine(
                    Path(raw) / f"salience-contract-{scenario.scenario_id}.db"
                )
                cognition_store_module._utc_now = _deterministic_fixture_clock(
                    datetime(2026, 4, 1, tzinfo=UTC)
                )
                try:
                    await apply_migrations(salience_engine)
                    salience_cognition = CognitionStore(salience_engine)
                    evidence_ids: dict[str, str] = {}
                    assertions: dict[str, Any] = {}
                    outcomes: dict[str, str] = {}
                    for step in scenario.steps:
                        operation = step_text(step, "op")
                        if operation == "evidence":
                            alias = step_text(step, "alias")
                            evidence_ids[alias] = await salience_cognition.append_evidence(
                                content=step_text(step, "content"),
                                source=step_text(step, "source"),
                                kind=str(step.get("kind", "user_turn")),
                                occurred_at=(
                                    str(step["occurred_at"])
                                    if step.get("occurred_at") is not None
                                    else None
                                ),
                            )
                        elif operation == "upsert":
                            alias = step_text(step, "alias")
                            evidence_ref = step.get("evidence_ref")
                            if evidence_ref is None:
                                source_evidence_id = None
                            else:
                                if (
                                    not isinstance(evidence_ref, str)
                                    or evidence_ref not in evidence_ids
                                ):
                                    raise ValueError(
                                        "salience upsert references unknown evidence"
                                    )
                                source_evidence_id = evidence_ids[evidence_ref]
                            assertion = await salience_cognition.upsert_assertion(
                                subject=step_text(step, "subject"),
                                predicate=step_text(step, "predicate"),
                                object=step_text(step, "object"),
                                source_evidence_id=source_evidence_id,
                                confidence=float(step.get("confidence", 1.0)),
                                importance=importance_from_spec(step.get("importance")),
                            )
                            assertions[alias] = assertion
                            outcomes[alias] = (
                                "accepted" if assertion is not None else "rejected"
                            )
                        elif operation == "forget":
                            alias = step_text(step, "alias")
                            assertion_ref = step_text(step, "assertion_ref")
                            assertion = assertions.get(assertion_ref)
                            if assertion is None:
                                raise ValueError(
                                    "salience forget references missing assertion"
                                )
                            forgotten = await salience_cognition.forget_assertion(
                                assertion.id
                            )
                            outcomes[alias] = "accepted" if forgotten else "rejected"
                        else:
                            raise ValueError(
                                f"unsupported salience step operation: {operation}"
                            )

                    for check in scenario.checks:
                        expected, actual = await evaluate_check(
                            check, assertions=assertions, outcomes=outcomes
                        )
                        salience_contract_cases.append(
                            SalienceContractCase(
                                case_id=step_text(check, "id"),
                                passed=actual == expected,
                                expected=expected,
                                actual=actual,
                                category=scenario.category,
                            )
                        )
                finally:
                    cognition_store_module._utc_now = salience_clock
                    await dispose_engine(salience_engine)
        finally:
            cognition_store_module._utc_now = salience_clock

        salience_contract = summarize_salience_contract(salience_contract_cases)
        salience_ok = int(salience_contract["failed"]) == 0

        salience_scale_results: list[dict[str, Any]] = []
        for scale_case in salience_spec.scale_cases:
            scale_engine = await create_engine(
                Path(raw) / f"salience-scale-{scale_case.case_id}.db"
            )
            await apply_migrations(scale_engine)
            scale_cognition = CognitionStore(scale_engine)
            scale_clock = cognition_store_module._utc_now
            cognition_store_module._utc_now = _deterministic_fixture_clock(
                datetime(2026, 5, 1, tzinfo=UTC)
            )
            try:
                profile_assertion_ids: dict[str, list[str]] = {
                    profile.profile_id: [] for profile in scale_case.profiles
                }
                async with scale_engine.begin() as scale_conn:
                    for profile in scale_case.profiles:
                        for index in range(profile.count):
                            evidence_id = await scale_cognition.append_evidence(
                                content=f"scale fixture {scale_case.case_id} {profile.profile_id}",
                                source=f"scale:{scale_case.case_id}:{profile.profile_id}",
                                _conn=scale_conn,
                            )
                            importance = (
                                ImportanceSignal(
                                    level=ImportanceLevel(profile.importance.level),
                                    basis=ImportanceBasis(profile.importance.basis),
                                )
                                if profile.importance is not None
                                else None
                            )
                            assertion = await scale_cognition.upsert_assertion(
                                subject="user",
                                predicate="likes",
                                object=f"{profile.object_prefix}{index:03d}",
                                source_evidence_id=evidence_id,
                                confidence=profile.confidence,
                                importance=importance,
                                _conn=scale_conn,
                            )
                            if assertion is None:
                                raise RuntimeError(
                                    "salience scale fixture was rejected: "
                                    f"{scale_case.case_id}/{profile.profile_id}/{index}"
                                )
                            profile_assertion_ids[profile.profile_id].append(assertion.id)

                    target_evidence_id = await scale_cognition.append_evidence(
                        content=f"scale fixture target {scale_case.case_id}",
                        source=f"scale:{scale_case.case_id}:target",
                        _conn=scale_conn,
                    )
                    target_assertion = await scale_cognition.upsert_assertion(
                        subject="user",
                        predicate="likes",
                        object=scale_case.target_object,
                        source_evidence_id=target_evidence_id,
                        confidence=scale_case.target_confidence,
                        importance=ImportanceSignal(
                            level=ImportanceLevel(scale_case.target_importance.level),
                            basis=ImportanceBasis(scale_case.target_importance.basis),
                        ),
                        _conn=scale_conn,
                    )
                    if target_assertion is None:
                        raise RuntimeError(
                            f"salience scale target was rejected: {scale_case.case_id}"
                        )

                neutral_selected, neutral_trace_id = (
                    await _retrieve_assertions_with_prefetch_policy(
                        scale_engine,
                        scale_case.query,
                        limit=scale_case.select_limit,
                        prefetch_policy=NEUTRAL_PREFETCH_POLICY,
                    )
                )
                salience_selected, salience_trace_id = (
                    await scale_cognition.search_active_with_trace(
                        scale_case.query,
                        limit=scale_case.select_limit,
                    )
                )

                async def scale_trace_rows(
                    trace_id: str | None,
                    *,
                    _scale_engine=scale_engine,
                ) -> tuple[dict[str, Any], ...]:
                    if trace_id is None:
                        raise RuntimeError("salience scale retrieval did not write a trace")
                    async with _scale_engine.connect() as conn:
                        raw_rows = (
                            await conn.execute(
                                text(
                                    "SELECT candidates_json FROM memory_retrieval_traces "
                                    "WHERE id = :id"
                                ),
                                {"id": trace_id},
                            )
                        ).scalar_one()
                    return tuple(
                        row for row in json.loads(raw_rows) if isinstance(row, dict)
                    )

                async def scale_route_rank(
                    trace_id: str | None,
                    *,
                    _scale_trace_rows=scale_trace_rows,
                    _target_id=target_assertion.id,
                    _route=scale_case.route,
                ) -> tuple[bool, int | None]:
                    rows = await _scale_trace_rows(trace_id)
                    for row in rows:
                        if row.get("id") != _target_id:
                            continue
                        stages = row.get("stage_ranks")
                        routes = stages.get("routes") if isinstance(stages, dict) else None
                        if isinstance(routes, dict) and _route in routes:
                            return True, int(routes[_route])
                    return False, None

                neutral_candidate, neutral_route_rank = await scale_route_rank(
                    neutral_trace_id
                )
                salience_candidate, salience_route_rank = await scale_route_rank(
                    salience_trace_id
                )
                active_salience_ids: set[str]
                async with scale_engine.connect() as conn:
                    active_salience_ids = {
                        str(assertion_id)
                        for assertion_id in (
                            await conn.execute(
                                text(
                                    "SELECT assertion_id FROM assertion_salience "
                                    "WHERE status = 'active'"
                                )
                            )
                        ).scalars()
                    }

                salience_rows_by_profile = {
                    profile_id: sum(
                        assertion_id in active_salience_ids
                        for assertion_id in assertion_ids
                    )
                    for profile_id, assertion_ids in profile_assertion_ids.items()
                }
                expected = scale_case.expectation
                actual = {
                    "neutral_candidate": neutral_candidate,
                    "salience_candidate": salience_candidate,
                    "neutral_selected": any(
                        item.id == target_assertion.id for item in neutral_selected
                    ),
                    "salience_selected": any(
                        item.id == target_assertion.id for item in salience_selected
                    ),
                    "salience_route_rank": salience_route_rank,
                    "assertion_count": sum(
                        len(assertion_ids)
                        for assertion_ids in profile_assertion_ids.values()
                    )
                    + 1,
                    "target_level": int(target_assertion.importance_level),
                    "salience_rows_by_profile": tuple(
                        sorted(salience_rows_by_profile.items())
                    ),
                }
                expected_values = {
                    "neutral_candidate": expected.neutral_candidate,
                    "salience_candidate": expected.salience_candidate,
                    "neutral_selected": expected.neutral_selected,
                    "salience_selected": expected.salience_selected,
                    "salience_route_rank": expected.salience_route_rank,
                    "assertion_count": expected.assertion_count,
                    "target_level": expected.target_level,
                    "salience_rows_by_profile": expected.salience_rows_by_profile,
                }
                scale_passed = actual == expected_values
                salience_scale_results.append(
                    {
                        "case_id": scale_case.case_id,
                        "category": scale_case.category,
                        "passed": scale_passed,
                        "expected": expected_values,
                        "actual": actual,
                        "neutral_route_rank": neutral_route_rank,
                        "salience_route_rank": salience_route_rank,
                    }
                )
            finally:
                cognition_store_module._utc_now = scale_clock
                await dispose_engine(scale_engine)

        salience_scale = {
            "cases": len(salience_scale_results),
            "passed": sum(bool(item["passed"]) for item in salience_scale_results),
            "failed": sum(not bool(item["passed"]) for item in salience_scale_results),
            "accuracy": round(
                sum(bool(item["passed"]) for item in salience_scale_results)
                / max(1, len(salience_scale_results)),
                4,
            ),
            "case_ids": [item["case_id"] for item in salience_scale_results],
            "failed_case_ids": [
                item["case_id"]
                for item in salience_scale_results
                if not item["passed"]
            ],
            "results": salience_scale_results,
        }
        salience_scale_ok = salience_scale["failed"] == 0
        await dispose_engine(engine)

    # `ignore_cleanup_errors=True` above is required by AGENTS.md (a held Windows
    # handle would otherwise turn a passing run into a spurious failure), but
    # "ignored" is not "removed". Measured 2026-10-18: `sora-memory-quality-*`
    # directories kept reappearing in `core/`, and this block is that prefix's
    # only writer. `remove_leftover` retries and then names the survivor on
    # stderr; it lives in `sora.scratch` so this script and `sora.evaluation`
    # share one implementation.
    remove_leftover(Path(raw))

    passed = sum(bool(item["pass"]) for item in results)
    failures = len(results) - passed
    answer_passed = sum(bool(item["answer_pass"]) for item in results)
    answerable = [item for item in results if item["expected_count"]]
    abstain = [item for item in results if not item["expected_count"]]
    expected_total = sum(int(item["expected_count"]) for item in answerable)
    relevant_total = sum(int(item["relevant_count"]) for item in answerable)
    reciprocal_ranks = [
        1.0 / int(item["first_hit_rank"])
        if item["first_hit_rank"] is not None
        else 0.0
        for item in answerable
    ]
    importance_total = sum(int(item["targets"]) for item in importance_results)
    importance_hits = sum(int(item["hits"]) for item in importance_results)
    vector_rerank_report = await run_vector_rerank_evaluation(
        ROOT / "evals" / "vector_rerank_scope_v1.json"
    )
    retrieval_stages = summarize_retrieval_stages(
        stage_cases,
        stage_probes,
        prefetch_comparisons,
        vector_rerank=vector_rerank_report["metrics"],
    )
    context_budget = evaluate_context_budget(
        cases=(
            {
                "id": case.id,
                "expected_keys": case.expected_keys,
                "selected_keys": tuple(id_to_key[item_id] for item_id in result["selected"]),
            }
            for case, result in zip(cases, results, strict=True)
        ),
        importance_probes=importance_results,
        fact_metadata={
            fact.key: {
                "confidence": fact.confidence,
                "importance_tier": fact.importance_tier,
            }
            for fact in facts
        },
    )
    retrieval_stages["context_budget"] = context_budget
    retrieval_stages["runtime_context_budget"] = runtime_context_budget
    importance_stages = retrieval_stages["importance"]
    importance_pairwise_precedence = {
        **importance_stages["pairwise_precedence"],
        "signal_name": importance_stages["signal_name"],
        "by_signal": {
            signal_name: summary["pairwise_precedence"]
            for signal_name, summary in importance_stages["by_signal"].items()
        },
        "by_cohort": {
            cohort: summary["pairwise_precedence"]
            for cohort, summary in importance_stages["by_cohort"].items()
        },
    }
    runtime_context_profiles = runtime_context_budget["profiles"]
    runtime_trace_ok = all(
        not bool(profile["trace_missing"])
        and float(profile["required_policy_retention"]) == 1.0
        for profile in runtime_context_profiles.values()
    )
    metrics = {
        "dataset_id": dataset.dataset_id,
        "dataset_version": dataset.version,
        "salience_contract_version": salience_spec.version,
        "cases": len(results),
        "strict_accuracy": round(answer_passed / max(1, len(results)), 4),
        "hit_at_1": round(
            sum(item["first_hit_rank"] == 1 for item in answerable) / max(1, len(answerable)),
            4,
        ),
        "recall_at_5": round(relevant_total / max(1, expected_total), 4),
        "mrr": round(sum(reciprocal_ranks) / max(1, len(reciprocal_ranks)), 4),
        "abstain_accuracy": round(
            sum(not item["selected"] for item in abstain) / max(1, len(abstain)), 4
        ),
        "importance_k": dataset.importance_limit,
        "importance_recall_at_k": round(
            importance_hits / max(1, importance_total), 4
        ),
        "importance_hits": importance_hits,
        "importance_targets": importance_total,
        "importance_metric_mode": (
            "diagnostic_only_explicit_salience_v6_pairwise_stage_prefetch_aware"
        ),
        "importance_pairwise_precedence": importance_pairwise_precedence,
        "salience_contract": salience_contract,
        "salience_scale": salience_scale,
        "retrieval_stages": retrieval_stages,
    }
    for item in results:
        mark = "PASS" if item["pass"] else "FAIL"
        selected_keys = [
            key for key, assertion_id in key_to_id.items() if assertion_id in item["selected"]
        ]
        print(
            f"{mark}  {item['id']}  {item['name']} "
            f"expected={','.join(sorted(item['expected'])) or 'abstain'} "
            f"selected={','.join(selected_keys) or 'abstain'}"
        )
    for item in importance_results:
        print(
            f"IMPORTANCE {item['id']} hits={item['hits']}/{item['targets']} "
            f"selected={','.join(item['selected_keys']) or 'abstain'}"
        )
    print("QUALITY_METRICS " + json.dumps(metrics, ensure_ascii=False, sort_keys=True))
    print(f"MEMORY_QUALITY_{'FAIL' if failures else 'OK'} {passed}/{len(results)}")
    for route, passed_route in prefetch_stress_results:
        print(f"PREFETCH_STRESS_{'OK' if passed_route else 'FAIL'} {route} 64 candidates")
    print(
        "PREFETCH_BM25_"
        f"{'OK' if fts_bm25_tie_ok else 'FAIL'} "
        "fts_literal 70 tied candidates including tombstone decoy"
    )
    print(
        f"SALIENCE_CONTRACT_{'OK' if salience_ok else 'FAIL'} "
        f"{salience_contract['passed']}/{salience_contract['cases']}"
    )
    print(
        f"SALIENCE_SCALE_{'OK' if salience_scale_ok else 'FAIL'} "
        f"{salience_scale['passed']}/{salience_scale['cases']}"
    )
    print(
        f"RUNTIME_CONTEXT_TRACE_{'OK' if runtime_trace_ok else 'FAIL'} "
        f"{len(runtime_context_profiles)} profiles"
    )
    return (
        1
        if (
            failures
            or not stress_ok
            or not salience_ok
            or not salience_scale_ok
            or not runtime_trace_ok
        )
        else 0
    )


def main() -> int:
    pin_scratch_root_or_force(ROOT)
    return asyncio.run(_run())


if __name__ == "__main__":
    raise SystemExit(main())


