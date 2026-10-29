"""Chinese retrieval sample.

FTS selects first. A configured embedding may only reorder facts the query
policy already allows. Time, contradiction, and abstain are decided by
``facts_for_query``, not cosine. VECTOR_RAW embeds
``encode_query_for_embedding`` / ``encode_fact_for_embedding`` and ranks
the five labeled facts with ``nearest_or_abstain``. Below
``VECTOR_ABSTAIN_MIN_COSINE`` is abstain. VECTOR_RAW_GATE is printed and
does not fail the process. VECTOR_REWRITE_GATE classifies paraphrases against
the closed prototype set, then runs ``facts_for_query`` on the canonical
question. VECTOR_OPEN_REWRITE_GATE uses paraphrases the closed set does
not cover. A historical SiliconFlow run under dataset v1 abstained on the
hukou query, while v1 incorrectly expected ``new-name``. Dataset v2 corrected
this to abstain because the fixture contains only a conversational name, not
a registered-name fact; v3 retains that evidence-based label.
VECTOR_LIBRARY_RAW_GATE is unrestricted
nearest neighbor over a larger distractor library. Those three are printed
and do not fail the process. Prints models and labels only; never the key.

Exit 2 when embedding is unconfigured, 1 when fused or policy-gated ranking
fails, 0 only when FTS, fused, and policy-gated ranking pass. Six-query
pass plus a closed rewrite or library gate is still not 11.4 acceptance.
Do not add a regex or exemplar to make VECTOR_OPEN_REWRITE_GATE pass.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import re
import tempfile
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from sora.cognition.retrieval import (
    PREDICATE_PROTOTYPES,
    align_prototype_with_query,
    encode_fact_for_embedding,
    encode_query_for_embedding,
    facts_for_query,
    match_query_prototype,
    nearest_or_abstain,
    retrieve_assertions,
)
from sora.cognition.store import CognitionStore
from sora.config import provider_env_file_settings
from sora.evaluation_data import (
    EmbeddingEvalCase,
    EvaluationFact,
    load_embedding_retrieval_dataset,
)
from sora.ports.embedding import EMBED_BATCH_SIZE, parse_embedding_response
from sora.scratch import pin_scratch_root_or_force
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.vector_math import cosine_similarity

DATASET_PATH = Path(__file__).resolve().parents[2] / "evals" / "embedding_retrieval_cn_v1.json"


@dataclass(slots=True)
class ProviderEvalStats:
    """Non-gating provider telemetry kept separate from quality gates."""

    request_counts: dict[str, int] = field(default_factory=dict)
    failed_requests: int = 0
    item_counts: dict[str, int] = field(default_factory=dict)
    durations_ms: dict[str, list[float]] = field(default_factory=dict)
    dimensions: set[int] = field(default_factory=set)
    quality_cases: dict[str, dict[str, bool]] = field(default_factory=dict)
    quality_cohorts: dict[str, dict[str, bool]] = field(default_factory=dict)
    abstention_cases: dict[str, tuple[bool, bool]] = field(default_factory=dict)
    abstention_cohorts: dict[str, dict[str, tuple[bool, bool]]] = field(
        default_factory=dict
    )

    def record(
        self,
        operation: str,
        *,
        duration_ms: float,
        item_count: int = 0,
        success: bool,
    ) -> None:
        self.request_counts[operation] = self.request_counts.get(operation, 0) + 1
        self.item_counts[operation] = self.item_counts.get(operation, 0) + max(0, item_count)
        self.durations_ms.setdefault(operation, []).append(round(duration_ms, 3))
        if not success:
            self.failed_requests += 1

    def record_dimension(self, vector: list[float]) -> None:
        if vector:
            self.dimensions.add(len(vector))

    def record_quality_case(
        self,
        group: str,
        case_id: str,
        passed: bool,
        *,
        cohort: str | None = None,
    ) -> None:
        cases = self.quality_cases.setdefault(group, {})
        if case_id in cases:
            raise ValueError(f"duplicate provider quality case id: {group}/{case_id}")
        cases[case_id] = passed
        if cohort is not None:
            if not cohort or cohort != cohort.strip():
                raise ValueError("provider quality cohort must be normalized")
            cohort_cases = self.quality_cohorts.setdefault(cohort, {})
            cohort_case_id = f"{group}:{case_id}"
            if cohort_case_id in cohort_cases:
                raise ValueError(
                    f"duplicate provider quality cohort case id: {cohort_case_id}"
                )
            cohort_cases[cohort_case_id] = passed

    def record_abstention_case(
        self,
        group: str,
        case_id: str,
        *,
        expected_abstain: bool,
        predicted_abstain: bool,
        cohort: str,
    ) -> None:
        if not cohort or cohort != cohort.strip():
            raise ValueError("abstention cohort must be normalized")
        key = f"{group}:{case_id}"
        if key in self.abstention_cases:
            raise ValueError(f"duplicate abstention case id: {key}")
        result = (expected_abstain, predicted_abstain)
        self.abstention_cases[key] = result
        self.abstention_cohorts.setdefault(cohort, {})[key] = result

    @staticmethod
    def _percentile(values: list[float], percentile: float) -> float | None:
        if not values:
            return None
        ordered = sorted(values)
        index = min(len(ordered) - 1, max(0, math.ceil(len(ordered) * percentile) - 1))
        return ordered[index]

    def as_dict(self) -> dict[str, object]:
        latency = {
            operation: {
                "count": len(values),
                "p50_ms": self._percentile(values, 0.50),
                "p95_ms": self._percentile(values, 0.95),
                "max_ms": max(values) if values else None,
            }
            for operation, values in sorted(self.durations_ms.items())
        }
        def summarize_quality_cases(
            grouped_cases: dict[str, dict[str, bool]],
        ) -> dict[str, dict[str, object]]:
            return {
                group: {
                    "cases": len(cases),
                    "case_ids": sorted(cases),
                    "passed": sum(cases.values()),
                    "failed": sum(not passed for passed in cases.values()),
                    "accuracy": round(sum(cases.values()) / max(1, len(cases)), 4),
                    "failed_case_ids": sorted(
                        case_id for case_id, passed in cases.items() if not passed
                    ),
                }
                for group, cases in sorted(grouped_cases.items())
            }

        quality = summarize_quality_cases(self.quality_cases)
        quality_cohorts = summarize_quality_cases(self.quality_cohorts)

        def summarize_abstention(
            cases: dict[str, tuple[bool, bool]],
        ) -> dict[str, object]:
            case_ids = sorted(cases)
            failed_case_ids = sorted(
                key
                for key, (expected_abstain, predicted_abstain) in cases.items()
                if expected_abstain != predicted_abstain
            )
            expected_count = sum(expected for expected, _predicted in cases.values())
            predicted_count = sum(predicted for _expected, predicted in cases.values())
            true_abstains = sum(
                expected and predicted for expected, predicted in cases.values()
            )
            false_answers = sum(
                expected and not predicted for expected, predicted in cases.values()
            )
            false_abstains = sum(
                not expected and predicted for expected, predicted in cases.values()
            )
            return {
                "cases": len(cases),
                "case_ids": case_ids,
                "expected_abstain_cases": expected_count,
                "predicted_abstain_cases": predicted_count,
                "true_abstains": true_abstains,
                "false_answers": false_answers,
                "false_abstains": false_abstains,
                "passed": len(cases) - len(failed_case_ids),
                "failed": len(failed_case_ids),
                "accuracy": round(
                    (len(cases) - len(failed_case_ids)) / max(1, len(cases)), 4
                ),
                "failed_case_ids": failed_case_ids,
            }

        return {
            "requests_total": sum(self.request_counts.values()),
            "failed_requests": self.failed_requests,
            "embedding_requests": self.request_counts.get("embedding", 0),
            "rerank_requests": self.request_counts.get("rerank", 0),
            "embedding_inputs": self.item_counts.get("embedding", 0),
            "rerank_documents": self.item_counts.get("rerank", 0),
            "embedding_dim": sorted(self.dimensions),
            "latency_ms": latency,
            "quality_cases": quality,
            "quality_cohorts": quality_cohorts,
            "abstention_quality": {
                **summarize_abstention(self.abstention_cases),
                "by_cohort": {
                    cohort: summarize_abstention(cases)
                    for cohort, cases in sorted(self.abstention_cohorts.items())
                },
            },
        }


def _post(
    url: str,
    key: str,
    payload: dict,
    *,
    stats: ProviderEvalStats | None = None,
    operation: str = "request",
    item_count: int = 0,
) -> dict:
    started = time.perf_counter()
    success = False
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            result = json.loads(resp.read().decode("utf-8"))
        success = True
        return result
    except Exception as exc:
        raise RuntimeError(f"{operation} request failed ({type(exc).__name__})") from None
    finally:
        if stats is not None:
            stats.record(
                operation,
                duration_ms=(time.perf_counter() - started) * 1000,
                item_count=item_count,
                success=success,
            )


def _embed(
    base: str,
    key: str,
    model: str,
    texts: list[str],
    *,
    stats: ProviderEvalStats,
) -> list[list[float]]:
    dimension: int | None = None
    vectors: list[list[float]] = []
    for start in range(0, len(texts), EMBED_BATCH_SIZE):
        batch = texts[start : start + EMBED_BATCH_SIZE]
        embedded = _post(
            base + "/embeddings",
            key,
            {"model": model, "input": batch},
            stats=stats,
            operation="embedding",
            item_count=len(batch),
        )
        batch_vectors = parse_embedding_response(
            embedded, len(batch), strict=True
        )
        for vector in batch_vectors:
            assert vector is not None
            if dimension is None:
                dimension = len(vector)
            elif len(vector) != dimension:
                raise ValueError(
                    "embedding response vectors must have a consistent dimension"
                )
            vectors.append(vector)
    return vectors


def _quality_cohort(
    expected: str | list[str] | tuple[str, ...],
    *,
    facts_by_id: dict[str, EvaluationFact],
    predicates_by_object: dict[str, set[str]],
) -> str:
    if isinstance(expected, (list, tuple)):
        predicates = {
            predicate
            for object_value in expected
            for predicate in predicates_by_object.get(object_value, set())
        }
    elif expected == "abstain":
        predicates = set()
    else:
        fact = facts_by_id.get(expected)
        predicates = {fact.predicate} if fact is not None else set()
    if not predicates:
        return "abstain"
    return next(iter(predicates)) if len(predicates) == 1 else "mixed"


def _embedding_input_groups(
    dataset,
    selected: list[tuple[EmbeddingEvalCase, list[str]]],
) -> dict[str, list[str]]:
    labels = list(dict.fromkeys(fact.object for fact in dataset.facts))
    queries = [case.query for case, _got in selected]
    proto_texts = [text for item in PREDICATE_PROTOTYPES for text in item.embed_texts]
    return {
        "labels": labels,
        "queries": queries,
        "encoded_queries": [encode_query_for_embedding(query) for query in queries],
        "encoded_facts": [
            encode_fact_for_embedding(fact) for fact in dataset.facts
        ],
        "rewrite_queries": [case.query for case in dataset.rewrite_cases],
        "open_rewrite_queries": [case.query for case in dataset.open_rewrite_cases],
        "proto_texts": proto_texts,
        "encoded_library": [
            encode_fact_for_embedding(fact) for fact in dataset.library_facts
        ],
        "encoded_library_queries": [
            encode_query_for_embedding(case.query)
            for case in dataset.library_raw_cases
        ],
    }


def _dry_run_plan(
    dataset,
    groups: dict[str, list[str]],
    *,
    rerank_enabled: bool,
) -> dict[str, object]:
    total_inputs = sum(len(items) for items in groups.values())
    batches = [
        min(EMBED_BATCH_SIZE, total_inputs - start)
        for start in range(0, total_inputs, EMBED_BATCH_SIZE)
    ]
    return {
        "dataset_id": dataset.dataset_id,
        "dataset_version": dataset.version,
        "dataset_case_count": dataset.case_count,
        "embedding_inputs": total_inputs,
        "embedding_batch_size": EMBED_BATCH_SIZE,
        "embedding_batches": batches,
        "embedding_requests": len(batches),
        "request_upper_bound": len(batches)
        + (len(dataset.vector_cases) if rerank_enabled else 0),
        "rerank_enabled": rerank_enabled,
        "rerank_cases": len(dataset.vector_cases) if rerank_enabled else 0,
        "quality_groups": {
            "fts": len(dataset.fts_cases),
            "fused": len(dataset.fts_cases),
            "vector_raw": len(dataset.vector_cases),
            "vector_policy": len(dataset.vector_cases),
            "rewrite": len(dataset.rewrite_cases),
            "open_rewrite": len(dataset.open_rewrite_cases),
            "library_raw": len(dataset.library_raw_cases),
        },
        "expected_abstain_cases": {
            "fts": sum(not case.expected for case in dataset.fts_cases),
            "vector": sum(case.expected == "abstain" for case in dataset.vector_cases),
            "rewrite": sum(case.expected == "abstain" for case in dataset.rewrite_cases),
            "open_rewrite": sum(
                case.expected == "abstain" for case in dataset.open_rewrite_cases
            ),
            "library_raw": sum(
                case.expected == "abstain" for case in dataset.library_raw_cases
            ),
        },
    }


async def _fts_cases(
    cases: tuple[EmbeddingEvalCase, ...],
) -> list[tuple[EmbeddingEvalCase, list[str]]]:
    pin_scratch_root_or_force()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        engine = await create_engine(Path(directory) / "state.db")
        await apply_migrations(engine)
        cog = CognitionStore(engine)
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
        selected: list[tuple[EmbeddingEvalCase, list[str]]] = []
        for case in cases:
            got = [item.object for item in (await retrieve_assertions(engine, case.query))[0]]
            selected.append((case, got))
            print(
                f"FTS {case.id} query={case.query} "
                f"selected={','.join(got) or '(empty)'}"
            )
        await dispose_engine(engine)
    return selected


def _fuse(
    selected: list[str], query_vector: list[float], fact_vectors: dict[str, list[float]]
) -> list[str]:
    if not selected:
        return []
    return sorted(
        selected,
        key=lambda item: -cosine_similarity(query_vector, fact_vectors[item]),
    )


def _nearest_label(
    query_vector: list[float],
    labels: list[str],
    vectors: dict[str, list[float]],
    *,
    min_cosine: float | None = None,
) -> tuple[str, float]:
    subset = {label: vectors[label] for label in labels if label in vectors}
    kwargs = {} if min_cosine is None else {"min_cosine": min_cosine}
    return nearest_or_abstain(query_vector, subset, **kwargs)


def _policy_labels(query: str, facts: tuple[EvaluationFact, ...]) -> list[str]:
    return [item.id for item in facts_for_query(query, list(facts))]


def _classified_rewrite(
    query: str,
    query_vector: list[float],
    proto_vectors: dict[str, list[list[float]]],
    facts: tuple[EvaluationFact, ...],
) -> tuple[str, str | None]:
    proto = align_prototype_with_query(
        query, match_query_prototype(query_vector, proto_vectors, query=query)
    )
    if proto is None or proto.unrecorded:
        return "abstain", None if proto is None else proto.id
    allowed = facts_for_query(proto.canonical_query, list(facts))
    return (allowed[0].id if allowed else "abstain"), proto.id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Provider-backed embedding evaluation")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the request/abstention plan without contacting a Provider",
    )
    parser.add_argument(
        "--max-requests",
        type=int,
        default=None,
        help=(
            "fail before network if the conservative embedding+rerank request "
            "upper bound exceeds this number"
        ),
    )
    args = parser.parse_args(argv)
    if args.max_requests is not None and args.max_requests < 1:
        parser.error("--max-requests must be positive")
    dataset = load_embedding_retrieval_dataset(DATASET_PATH)
    stats = ProviderEvalStats()
    facts_by_id = {fact.id: fact for fact in dataset.library_facts}
    predicates_by_object: dict[str, set[str]] = {}
    for fact in dataset.library_facts:
        predicates_by_object.setdefault(fact.object, set()).add(fact.predicate)
    selected = asyncio.run(_fts_cases(dataset.fts_cases))
    fts_expected = {
        case.query: list(case.expected)
        for case in dataset.fts_cases
        if isinstance(case.expected, tuple)
    }
    vector_cases_by_query = {case.query: case for case in dataset.vector_cases}
    for case, got in selected:
        expected = fts_expected[case.query]
        cohort = _quality_cohort(
            expected,
            facts_by_id=facts_by_id,
            predicates_by_object=predicates_by_object,
        )
        stats.record_quality_case(
            "fts",
            case.id,
            got == expected,
            cohort=cohort,
        )
        stats.record_abstention_case(
            "fts",
            case.id,
            expected_abstain=not expected,
            predicted_abstain=not got,
            cohort=cohort,
        )
    fts_ok = all(stats.quality_cases["fts"].values())
    print(f"FTS_GATE {'pass' if fts_ok else 'fail'}")
    # Same resolution as runtime settings functions: real env first, the local
    # provider config file as fallback (never the registry).
    file_settings = provider_env_file_settings()

    def pick(name: str) -> str:
        return os.environ.get(name, "") or file_settings.get(name, "")

    groups = _embedding_input_groups(dataset, selected)
    plan = _dry_run_plan(
        dataset,
        groups,
        rerank_enabled=bool(pick("SORA_RERANK_MODEL").strip()),
    )
    budget = args.max_requests
    if budget is None:
        raw_budget = os.environ.get("SORA_EVAL_MAX_PROVIDER_REQUESTS", "").strip()
        if raw_budget:
            try:
                budget = int(raw_budget)
            except ValueError:
                print("PROVIDER_BUDGET_FAIL reason=invalid_budget")
                return 2
            if budget < 1:
                print("PROVIDER_BUDGET_FAIL reason=invalid_budget")
                return 2
    if budget is not None and plan["request_upper_bound"] > budget:
        print(
            "PROVIDER_BUDGET_FAIL "
            f"request_upper_bound={plan['request_upper_bound']} max_requests={budget}"
        )
        return 2
    if args.dry_run:
        print("EMBED_PLAN " + json.dumps(plan, ensure_ascii=False, sort_keys=True))
        return 0
    key = pick("SORA_EMBEDDING_API_KEY")
    base = pick("SORA_EMBEDDING_BASE_URL").rstrip("/")
    model = pick("SORA_EMBEDDING_MODEL")
    rerank = pick("SORA_RERANK_MODEL")
    if not key or not base or not model:
        print("EMBED_EVAL profile=unconfigured vector=disabled")
        print("FUSED not_run reason=unconfigured")
        print("VECTOR_GATE not_run reason=unconfigured")
        return 2
    labels = groups["labels"]
    queries = groups["queries"]
    encoded_queries = groups["encoded_queries"]
    rewrite_queries = groups["rewrite_queries"]
    open_rewrite_queries = groups["open_rewrite_queries"]
    proto_texts = groups["proto_texts"]
    proto_counts = [len(item.embed_texts) for item in PREDICATE_PROTOTYPES]
    embedding_inputs = [
        text
        for group in (
            "labels",
            "queries",
            "encoded_queries",
            "encoded_facts",
            "rewrite_queries",
            "open_rewrite_queries",
            "proto_texts",
            "encoded_library",
            "encoded_library_queries",
        )
        for text in groups[group]
    ]
    vectors = _embed(
        base,
        key,
        model,
        embedding_inputs,
        stats=stats,
    )
    stats.record_dimension(vectors[0])
    fused_vectors = dict(zip(labels, vectors[: len(labels)], strict=True))
    query_offset = len(labels)
    encoded_offset = query_offset + len(queries)
    fact_offset = encoded_offset + len(encoded_queries)
    rewrite_offset = fact_offset + len(dataset.facts)
    open_offset = rewrite_offset + len(rewrite_queries)
    proto_offset = open_offset + len(open_rewrite_queries)
    library_offset = proto_offset + len(proto_texts)
    library_query_offset = library_offset + len(dataset.library_facts)
    query_vectors = vectors[query_offset:encoded_offset]
    encoded_query_vectors = vectors[encoded_offset:fact_offset]
    fact_vectors = dict(
        zip(
            [fact.id for fact in dataset.facts],
            vectors[fact_offset:rewrite_offset],
            strict=True,
        )
    )
    rewrite_vectors = vectors[rewrite_offset:open_offset]
    open_rewrite_vectors = vectors[open_offset:proto_offset]
    proto_vectors: dict[str, list[list[float]]] = {}
    cursor = proto_offset
    for proto, count in zip(PREDICATE_PROTOTYPES, proto_counts, strict=True):
        proto_vectors[proto.id] = vectors[cursor : cursor + count]
        cursor += count
    library_vectors = dict(
        zip(
            [fact.id for fact in dataset.library_facts],
            vectors[library_offset:library_query_offset],
            strict=True,
        )
    )
    library_query_vectors = vectors[library_query_offset:]
    print(
        "EMBED_EVAL profile=configured "
        f"embedding_model={model} rerank_model={rerank or 'none'} dim={len(vectors[0])}"
    )
    fused_ok = fts_ok
    for offset, (fts_case, chosen) in enumerate(selected):
        query = fts_case.query
        fused = _fuse(chosen, query_vectors[offset], fused_vectors)
        expected = fts_expected[query]
        cohort = _quality_cohort(
            expected,
            facts_by_id=facts_by_id,
            predicates_by_object=predicates_by_object,
        )
        passed = fused == expected
        stats.record_quality_case(
            "fused",
            fts_case.id,
            passed,
            cohort=cohort,
        )
        stats.record_abstention_case(
            "fused",
            fts_case.id,
            expected_abstain=not expected,
            predicted_abstain=not fused,
            cohort=cohort,
        )
        print(
            f"FUSED {fts_case.id} query={query} selected={','.join(fused) or '(empty)'} "
            f"{'pass' if passed else 'fail'}"
        )
        if not passed:
            fused_ok = False
    print(f"FUSED_GATE {'pass' if fused_ok else 'fail'}")
    quality_ok = True
    raw_ok = True
    raw_ids = [fact.id for fact in dataset.facts]
    for offset, query in enumerate(queries):
        vector_case = vector_cases_by_query[query]
        raw_label, raw_score = _nearest_label(
            encoded_query_vectors[offset], raw_ids, fact_vectors
        )
        raw_hit = raw_label == dataset.vector_expect[query]
        vector_cohort = _quality_cohort(
            str(vector_case.expected),
            facts_by_id=facts_by_id,
            predicates_by_object=predicates_by_object,
        )
        stats.record_quality_case(
            "vector_raw", vector_case.id, raw_hit, cohort=vector_cohort
        )
        stats.record_abstention_case(
            "vector_raw",
            vector_case.id,
            expected_abstain=dataset.vector_expect[query] == "abstain",
            predicted_abstain=raw_label == "abstain",
            cohort=vector_cohort,
        )
        raw_ok = raw_ok and raw_hit
        print(
            f"VECTOR_RAW {vector_case.id} query={query} nearest={raw_label} "
            f"score={round(raw_score, 4)} expect={dataset.vector_expect[query]} "
            f"{'pass' if raw_hit else 'fail'}"
        )
        allowed = _policy_labels(query, dataset.facts)
        label, score = _nearest_label(
            encoded_query_vectors[offset],
            allowed,
            fact_vectors,
            min_cosine=0.0,
        )
        ok = label == dataset.vector_expect[query]
        stats.record_quality_case(
            "vector_policy", vector_case.id, ok, cohort=vector_cohort
        )
        stats.record_abstention_case(
            "vector_policy",
            vector_case.id,
            expected_abstain=dataset.vector_expect[query] == "abstain",
            predicted_abstain=label == "abstain",
            cohort=vector_cohort,
        )
        quality_ok = quality_ok and ok
        print(
            f"VECTOR {vector_case.id} query={query} nearest={label} "
            f"allowed={','.join(allowed) or '(empty)'} "
            f"score={round(score, 4)} expect={dataset.vector_expect[query]} "
            f"{'pass' if ok else 'fail'}"
        )
        if rerank:
            if not allowed:
                rerank_pass = dataset.vector_expect[query] == "abstain"
                stats.record_quality_case(
                    "rerank", vector_case.id, rerank_pass, cohort=vector_cohort
                )
                stats.record_abstention_case(
                    "rerank",
                    vector_case.id,
                    expected_abstain=dataset.vector_expect[query] == "abstain",
                    predicted_abstain=True,
                    cohort=vector_cohort,
                )
                print(
                    f"RERANK {vector_case.id} query={query} nearest=abstain score=0.0 "
                    f"{'pass' if rerank_pass else 'fail'}"
                )
                quality_ok = quality_ok and rerank_pass
                continue
            ranked_facts = [fact for fact in dataset.facts if fact.id in allowed]
            documents = [encode_fact_for_embedding(fact) for fact in ranked_facts]
            result = _post(
                base + "/rerank",
                key,
                {
                    "model": rerank,
                    "query": encode_query_for_embedding(query),
                    "documents": documents,
                    "top_n": 1,
                },
                stats=stats,
                operation="rerank",
                item_count=len(documents),
            )
            hit = result["results"][0]
            rerank_label = ranked_facts[hit["index"]].id
            rerank_ok = rerank_label == dataset.vector_expect[query]
            stats.record_quality_case(
                "rerank", vector_case.id, rerank_ok, cohort=vector_cohort
            )
            stats.record_abstention_case(
                "rerank",
                vector_case.id,
                expected_abstain=dataset.vector_expect[query] == "abstain",
                predicted_abstain=False,
                cohort=vector_cohort,
            )
            quality_ok = quality_ok and rerank_ok
            print(
                f"RERANK {vector_case.id} query={query} nearest={rerank_label} "
                f"score={round(hit['relevance_score'], 4)} "
                f"{'pass' if rerank_ok else 'fail'}"
            )
    print(f"VECTOR_RAW_GATE {'pass' if raw_ok else 'fail'}")
    print(f"VECTOR_GATE {'pass' if quality_ok else 'fail'}")
    rewrite_ok = True
    for offset, case in enumerate(dataset.rewrite_cases):
        query, expect = case.query, str(case.expected)
        label, proto_id = _classified_rewrite(
            query, rewrite_vectors[offset], proto_vectors, dataset.library_facts
        )
        hit = label == expect
        stats.record_quality_case(
            "rewrite",
            case.id,
            hit,
            cohort=_quality_cohort(
                expect,
                facts_by_id=facts_by_id,
                predicates_by_object=predicates_by_object,
            ),
        )
        rewrite_cohort = _quality_cohort(
            expect,
            facts_by_id=facts_by_id,
            predicates_by_object=predicates_by_object,
        )
        stats.record_abstention_case(
            "rewrite",
            case.id,
            expected_abstain=expect == "abstain",
            predicted_abstain=label == "abstain",
            cohort=rewrite_cohort,
        )
        rewrite_ok = rewrite_ok and hit
        print(
            f"REWRITE {case.id} query={query} proto={proto_id} nearest={label} "
            f"expect={expect} {'pass' if hit else 'fail'}"
        )
    print(f"VECTOR_REWRITE_GATE {'pass' if rewrite_ok else 'fail'}")
    open_ok = True
    for offset, case in enumerate(dataset.open_rewrite_cases):
        query, expect = case.query, str(case.expected)
        label, proto_id = _classified_rewrite(
            query, open_rewrite_vectors[offset], proto_vectors, dataset.library_facts
        )
        hit = label == expect
        stats.record_quality_case(
            "open_rewrite",
            case.id,
            hit,
            cohort=_quality_cohort(
                expect,
                facts_by_id=facts_by_id,
                predicates_by_object=predicates_by_object,
            ),
        )
        open_cohort = _quality_cohort(
            expect,
            facts_by_id=facts_by_id,
            predicates_by_object=predicates_by_object,
        )
        stats.record_abstention_case(
            "open_rewrite",
            case.id,
            expected_abstain=expect == "abstain",
            predicted_abstain=label == "abstain",
            cohort=open_cohort,
        )
        open_ok = open_ok and hit
        print(
            f"OPEN_REWRITE {case.id} query={query} proto={proto_id} nearest={label} "
            f"expect={expect} {'pass' if hit else 'fail'}"
        )
    print(f"VECTOR_OPEN_REWRITE_GATE {'pass' if open_ok else 'fail'}")
    library_ok = True
    library_ids = [fact.id for fact in dataset.library_facts]
    for offset, case in enumerate(dataset.library_raw_cases):
        query = case.query
        label, score = nearest_or_abstain(
            library_query_vectors[offset],
            {item: library_vectors[item] for item in library_ids},
        )
        expect = str(case.expected)
        hit = label == expect
        stats.record_quality_case(
            "library_raw",
            case.id,
            hit,
            cohort=_quality_cohort(
                expect,
                facts_by_id=facts_by_id,
                predicates_by_object=predicates_by_object,
            ),
        )
        library_cohort = _quality_cohort(
            expect,
            facts_by_id=facts_by_id,
            predicates_by_object=predicates_by_object,
        )
        stats.record_abstention_case(
            "library_raw",
            case.id,
            expected_abstain=expect == "abstain",
            predicted_abstain=label == "abstain",
            cohort=library_cohort,
        )
        library_ok = library_ok and hit
        print(
            f"VECTOR_LIBRARY_RAW {case.id} query={query} nearest={label} "
            f"score={round(score, 4)} expect={expect} {'pass' if hit else 'fail'}"
        )
    print(f"VECTOR_LIBRARY_RAW_GATE {'pass' if library_ok else 'fail'}")
    explicit_profile = os.environ.get("SORA_EMBEDDING_PROFILE", "").strip()
    provider_host = urlsplit(base).hostname or ""
    profile = explicit_profile or provider_host or "unlabeled"
    profile = re.sub(r"[^A-Za-z0-9_.:-]", "_", profile)[:80] or "unlabeled"
    telemetry = {
        "dataset_id": dataset.dataset_id,
        "dataset_version": dataset.version,
        "dataset_case_count": dataset.case_count,
        "provider_profile": profile,
        "embedding_model": model,
        "rerank_model": rerank or None,
        **stats.as_dict(),
    }
    print("EMBED_METRICS " + json.dumps(telemetry, ensure_ascii=False, sort_keys=True))
    if not fused_ok or not quality_ok:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
