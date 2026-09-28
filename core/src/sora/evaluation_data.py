"""Versioned, local evaluation dataset contracts.

Evaluation labels are data, not executable plugin code. Dataset loaders validate
the complete shape before an evaluator can contact an external provider.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sora.cognition.retrieval_eval import EVALUATION_LAYERS, StageOrderExpectation
from sora.cognition.salience_eval import (
    SalienceContractSpec,
    parse_salience_contract,
)
from sora.runtime.lifecycle_eval import (
    RUNTIME_MEMORY_LIFECYCLE_CHECKS,
    RUNTIME_MEMORY_LIFECYCLE_SCENARIOS,
)


@dataclass(frozen=True, slots=True)
class EvaluationFact:
    id: str
    subject: str
    predicate: str
    object: str
    status: str
    created_at: str
    text: str


@dataclass(frozen=True, slots=True)
class EmbeddingEvalCase:
    id: str
    query: str
    expected: str | tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EmbeddingRetrievalDataset:
    dataset_id: str
    version: int
    facts: tuple[EvaluationFact, ...]
    library_extra_facts: tuple[EvaluationFact, ...]
    fts_cases: tuple[EmbeddingEvalCase, ...]
    vector_cases: tuple[EmbeddingEvalCase, ...]
    rewrite_cases: tuple[EmbeddingEvalCase, ...]
    open_rewrite_cases: tuple[EmbeddingEvalCase, ...]
    library_raw_cases: tuple[EmbeddingEvalCase, ...]

    @property
    def case_count(self) -> int:
        return sum(
            len(cases)
            for cases in (
                self.fts_cases,
                self.vector_cases,
                self.rewrite_cases,
                self.open_rewrite_cases,
                self.library_raw_cases,
            )
        )

    @property
    def library_facts(self) -> tuple[EvaluationFact, ...]:
        return (*self.facts, *self.library_extra_facts)

    @property
    def vector_expect(self) -> dict[str, str]:
        return {
            case.query: str(case.expected)
            for case in self.vector_cases
            if isinstance(case.expected, str)
        }

    @property
    def library_raw_expect(self) -> dict[str, str]:
        return {
            case.query: str(case.expected)
            for case in self.library_raw_cases
            if isinstance(case.expected, str)
        }


@dataclass(frozen=True, slots=True)
class MemoryEvaluationFact:
    key: str
    subject: str
    predicate: str
    object: str
    confidence: float
    importance_tier: str
    evidence: str
    occurred_at: str | None = None


@dataclass(frozen=True, slots=True)
class MemoryRetrievalCase:
    id: str
    name: str
    query: str
    expected_keys: tuple[str, ...]
    evaluation_layers: frozenset[str]
    stage_order_expectations: tuple[StageOrderExpectation, ...] = ()


@dataclass(frozen=True, slots=True)
class MemoryImportanceProbe:
    id: str
    query: str
    limit: int
    important_keys: tuple[str, ...]
    basis: str
    comparison_keys: tuple[str, ...]
    comparison_basis: str | None


@dataclass(frozen=True, slots=True)
class MemoryRetrievalDataset:
    dataset_id: str
    version: int
    description: str
    facts: tuple[MemoryEvaluationFact, ...]
    cases: tuple[MemoryRetrievalCase, ...]
    importance_probes: tuple[MemoryImportanceProbe, ...]
    answer_limit: int
    importance_limit: int
    salience_contract: SalienceContractSpec


@dataclass(frozen=True, slots=True)
class RuntimeMemoryLifecycleCase:
    """One declarative scenario executed by the real runtime evaluator."""

    id: str
    name: str
    scenario: str
    category: str
    messages: tuple[str, ...]
    query: str
    primary_value: str
    secondary_value: str | None = None
    evidence_text: str | None = None
    occurred_at: str | None = None
    context_profile_id: str = "default"
    context_max_tokens: int = 4096
    noise_items: int = 0


@dataclass(frozen=True, slots=True)
class RuntimeMemoryLifecycleDataset:
    dataset_id: str
    version: int
    description: str
    cases: tuple[RuntimeMemoryLifecycleCase, ...]

    @property
    def case_count(self) -> int:
        return len(self.cases)


@dataclass(frozen=True, slots=True)
class SharedProjectLifecycleCase:
    """One declarative scenario for the 11.5 shared-project evaluator."""

    id: str
    name: str
    scenario: str
    category: str
    checks: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SharedProjectLifecycleDataset:
    dataset_id: str
    version: int
    description: str
    cases: tuple[SharedProjectLifecycleCase, ...]

    @property
    def case_count(self) -> int:
        return len(self.cases)


def _object(value: object, *, label: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{label} must be an object")
    return value


def _string(mapping: Mapping[str, object], key: str, *, label: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label}.{key} must be a non-empty string")
    return value


def _facts(value: object, *, label: str) -> tuple[EvaluationFact, ...]:
    if not isinstance(value, list):
        raise ValueError(f"{label} must be an array")
    facts: list[EvaluationFact] = []
    ids: set[str] = set()
    for index, item in enumerate(value):
        row_label = f"{label}[{index}]"
        row = _object(item, label=row_label)
        fact = EvaluationFact(
            id=_string(row, "id", label=row_label),
            subject=_string(row, "subject", label=row_label),
            predicate=_string(row, "predicate", label=row_label),
            object=_string(row, "object", label=row_label),
            status=_string(row, "status", label=row_label),
            created_at=_string(row, "created_at", label=row_label),
            text=_string(row, "text", label=row_label),
        )
        if fact.id in ids:
            raise ValueError(f"duplicate fact id in {label}: {fact.id}")
        if fact.status not in {"active", "superseded"}:
            raise ValueError(f"unsupported fact status in {row_label}: {fact.status}")
        ids.add(fact.id)
        facts.append(fact)
    return tuple(facts)


def _cases(
    value: object,
    *,
    label: str,
    list_expected: bool,
) -> tuple[EmbeddingEvalCase, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{label} must be a non-empty array")
    cases: list[EmbeddingEvalCase] = []
    queries: set[str] = set()
    case_ids: set[str] = set()
    for index, item in enumerate(value):
        row_label = f"{label}[{index}]"
        row = _object(item, label=row_label)
        case_id = _string(row, "id", label=row_label)
        if case_id in case_ids:
            raise ValueError(f"duplicate case id in {label}: {case_id}")
        query = _string(row, "query", label=row_label)
        if query in queries:
            raise ValueError(f"duplicate query in {label}: {query}")
        case_ids.add(case_id)
        queries.add(query)
        expected = row.get("expected")
        if list_expected:
            if not isinstance(expected, list) or not all(
                isinstance(entry, str) and entry.strip() for entry in expected
            ):
                raise ValueError(f"{row_label}.expected must be an array of non-empty strings")
            cases.append(EmbeddingEvalCase(case_id, query, tuple(expected)))
        else:
            if not isinstance(expected, str) or not expected.strip():
                raise ValueError(f"{row_label}.expected must be a non-empty string")
            cases.append(EmbeddingEvalCase(case_id, query, expected))
    return tuple(cases)


def parse_embedding_retrieval_dataset(value: object) -> EmbeddingRetrievalDataset:
    """Validate and parse the provider-backed Chinese retrieval dataset."""

    raw = _object(value, label="embedding dataset")
    dataset_id = _string(raw, "dataset_id", label="embedding dataset")
    version = raw.get("version")
    if type(version) is not int:
        raise ValueError("embedding dataset.version must be an integer")
    if dataset_id != "sora-embedding-retrieval-cn-v1" or version != 3:
        raise ValueError(f"unsupported embedding retrieval dataset: {dataset_id} v{version}")

    facts = _facts(raw.get("facts"), label="facts")
    extra_facts = _facts(raw.get("library_extra_facts"), label="library_extra_facts")
    all_ids = [fact.id for fact in (*facts, *extra_facts)]
    if len(all_ids) != len(set(all_ids)):
        raise ValueError("fact ids must be unique across retrieval libraries")
    fact_ids = set(all_ids)
    primary_fact_ids = {fact.id for fact in facts}

    raw_fts_cases = _cases(raw.get("fts_cases"), label="fts_cases", list_expected=True)
    raw_vector_cases = _cases(
        raw.get("vector_cases"), label="vector_cases", list_expected=False
    )
    raw_rewrite_cases = _cases(
        raw.get("rewrite_cases"), label="rewrite_cases", list_expected=False
    )
    raw_open_cases = _cases(
        raw.get("open_rewrite_cases"), label="open_rewrite_cases", list_expected=False
    )
    raw_library_cases = _cases(
        raw.get("library_raw_cases"), label="library_raw_cases", list_expected=False
    )

    all_cases = (
        *raw_fts_cases,
        *raw_vector_cases,
        *raw_rewrite_cases,
        *raw_open_cases,
        *raw_library_cases,
    )
    all_case_ids = [case.id for case in all_cases]
    if len(all_case_ids) != len(set(all_case_ids)):
        raise ValueError("embedding case ids must be unique across all cohorts")

    fts_queries = {case.query for case in raw_fts_cases}
    vector_queries = {case.query for case in raw_vector_cases}
    if fts_queries != vector_queries:
        raise ValueError("vector_cases must cover exactly the fts_cases queries")

    for case in raw_vector_cases:
        query, expected = case.query, case.expected
        if expected != "abstain" and expected not in primary_fact_ids:
            raise ValueError(f"unknown vector fact id for query {query!r}: {expected}")
    for case in (*raw_rewrite_cases, *raw_open_cases):
        query, expected = case.query, case.expected
        if expected != "abstain" and expected not in fact_ids:
            raise ValueError(f"unknown expected fact id for query {query!r}: {expected}")
    for case in raw_fts_cases:
        query, expected = case.query, case.expected
        if not isinstance(expected, tuple):
            raise ValueError(f"invalid expected FTS shape for query {query!r}")
        unknown = set(expected) - {fact.object for fact in facts}
        if unknown:
            raise ValueError(f"unknown expected FTS fact for query {query!r}: {sorted(unknown)}")
    for case in raw_library_cases:
        query, expected = case.query, case.expected
        if expected != "abstain" and expected not in fact_ids:
            raise ValueError(f"unknown expected library fact for query {query!r}: {expected}")

    return EmbeddingRetrievalDataset(
        dataset_id=dataset_id,
        version=version,
        facts=facts,
        library_extra_facts=extra_facts,
        fts_cases=raw_fts_cases,
        vector_cases=raw_vector_cases,
        rewrite_cases=raw_rewrite_cases,
        open_rewrite_cases=raw_open_cases,
        library_raw_cases=raw_library_cases,
    )


def _positive_int(mapping: Mapping[str, object], key: str, *, label: str) -> int:
    value = mapping.get(key)
    if type(value) is not int or value < 1:
        raise ValueError(f"{label}.{key} must be a positive integer")
    return value


def _unique_strings(value: object, *, label: str, allow_empty: bool) -> tuple[str, ...]:
    if not isinstance(value, list) or (not value and not allow_empty):
        qualifier = "array" if allow_empty else "non-empty array"
        raise ValueError(f"{label} must be a {qualifier}")
    if any(not isinstance(item, str) or not item.strip() for item in value):
        raise ValueError(f"{label} must contain non-empty strings")
    items = tuple(value)
    if len(items) != len(set(items)):
        raise ValueError(f"{label} must not contain duplicates")
    return items


def _confidence(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        normalized = float(value)
    except (OverflowError, ValueError):
        return None
    return (
        normalized
        if math.isfinite(normalized) and 0.0 <= normalized <= 1.0
        else None
    )


def _memory_facts(value: object) -> tuple[MemoryEvaluationFact, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError("facts must be a non-empty array")
    facts: list[MemoryEvaluationFact] = []
    keys: set[str] = set()
    for index, item in enumerate(value):
        label = f"facts[{index}]"
        row = _object(item, label=label)
        key = _string(row, "key", label=label)
        if key in keys:
            raise ValueError(f"duplicate memory fact key: {key}")
        confidence = _confidence(row.get("confidence"))
        if confidence is None:
            raise ValueError(f"{label}.confidence must be a finite number from 0 to 1")
        keys.add(key)
        facts.append(
            MemoryEvaluationFact(
                key=key,
                subject=_string(row, "subject", label=label),
                predicate=_string(row, "predicate", label=label),
                object=_string(row, "object", label=label),
                confidence=confidence,
                importance_tier=_string(row, "importance_tier", label=label),
                evidence=_string(row, "evidence", label=label),
                occurred_at=_optional_event_time(
                    row.get("occurred_at"), label=f"{label}.occurred_at"
                ),
            )
        )
    return tuple(facts)


def _optional_event_time(value: object, *, label: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be an ISO 8601 timestamp with timezone")
    normalized = f"{value[:-1]}+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"{label} must be an ISO 8601 timestamp with timezone") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{label} must be an ISO 8601 timestamp with timezone")
    return value


def _stage_order_expectations(
    value: object, *, label: str, fact_keys: set[str]
) -> tuple[StageOrderExpectation, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ValueError(f"{label} must be an array")
    expectations: list[StageOrderExpectation] = []
    seen: set[tuple[str, str, str]] = set()
    for index, item in enumerate(value):
        item_label = f"{label}[{index}]"
        row = _object(item, label=item_label)
        expectation = StageOrderExpectation(
            stage=_string(row, "stage", label=item_label),
            before_key=_string(row, "before_key", label=item_label),
            after_key=_string(row, "after_key", label=item_label),
        )
        unknown_keys = {expectation.before_key, expectation.after_key} - fact_keys
        if unknown_keys:
            raise ValueError(
                f"{item_label} references unknown fact key(s): {sorted(unknown_keys)}"
            )
        identity = (
            expectation.stage,
            expectation.before_key,
            expectation.after_key,
        )
        if identity in seen:
            raise ValueError(f"{label} must not contain duplicate expectations")
        seen.add(identity)
        expectations.append(expectation)
    return tuple(expectations)


def _memory_retrieval_cases(
    value: object, *, fact_keys: set[str], reserved_ids: set[str]
) -> tuple[MemoryRetrievalCase, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError("cases must be a non-empty array")
    cases: list[MemoryRetrievalCase] = []
    for index, item in enumerate(value):
        label = f"cases[{index}]"
        row = _object(item, label=label)
        case_id = _string(row, "id", label=label)
        if case_id in reserved_ids:
            raise ValueError(f"duplicate memory evaluation id: {case_id}")
        reserved_ids.add(case_id)
        expected_keys = _unique_strings(
            row.get("expected_keys"),
            label=f"{label}.expected_keys",
            allow_empty=True,
        )
        unknown_keys = set(expected_keys) - fact_keys
        if unknown_keys:
            raise ValueError(
                f"{label}.expected_keys reference unknown fact key(s): "
                f"{sorted(unknown_keys)}"
            )
        raw_layers = _unique_strings(
            row.get("evaluation_layers"),
            label=f"{label}.evaluation_layers",
            allow_empty=False,
        )
        unknown_layers = set(raw_layers) - EVALUATION_LAYERS
        if unknown_layers:
            raise ValueError(
                f"{label}.evaluation_layers contain unknown layer(s): "
                f"{sorted(unknown_layers)}"
            )
        if "candidate_pool" not in raw_layers:
            raise ValueError(f"{label}.evaluation_layers must include candidate_pool")
        stage_order_expectations = _stage_order_expectations(
            row.get("stage_order_expectations"),
            label=f"{label}.stage_order_expectations",
            fact_keys=fact_keys,
        )
        if any(
            expectation.stage in {"baseline", "reranked"}
            or expectation.stage.startswith("signal:")
            for expectation in stage_order_expectations
        ) and "ranker" not in raw_layers:
            raise ValueError(
                f"{label}.evaluation_layers must include ranker for rank-stage expectations"
            )
        if any(
            expectation.stage == "selected"
            for expectation in stage_order_expectations
        ) and "final_selection" not in raw_layers:
            raise ValueError(
                f"{label}.evaluation_layers must include final_selection "
                "for selected-stage expectations"
            )
        cases.append(
            MemoryRetrievalCase(
                id=case_id,
                name=_string(row, "name", label=label),
                query=_string(row, "query", label=label),
                expected_keys=expected_keys,
                evaluation_layers=frozenset(raw_layers),
                stage_order_expectations=stage_order_expectations,
            )
        )
    return tuple(cases)


def _memory_importance_probes(
    value: object, *, fact_keys: set[str], reserved_ids: set[str]
) -> tuple[MemoryImportanceProbe, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError("importance_probes must be a non-empty array")
    probes: list[MemoryImportanceProbe] = []
    for index, item in enumerate(value):
        label = f"importance_probes[{index}]"
        row = _object(item, label=label)
        probe_id = _string(row, "id", label=label)
        if probe_id in reserved_ids:
            raise ValueError(f"duplicate memory evaluation id: {probe_id}")
        reserved_ids.add(probe_id)
        important_keys = _unique_strings(
            row.get("important_keys"),
            label=f"{label}.important_keys",
            allow_empty=False,
        )
        unknown_keys = set(important_keys) - fact_keys
        if unknown_keys:
            raise ValueError(
                f"{label}.important_keys reference unknown fact key(s): "
                f"{sorted(unknown_keys)}"
            )
        comparison_keys = _unique_strings(
            row.get("comparison_keys", []),
            label=f"{label}.comparison_keys",
            allow_empty=True,
        )
        unknown_comparisons = set(comparison_keys) - fact_keys
        if unknown_comparisons:
            raise ValueError(
                f"{label}.comparison_keys reference unknown fact key(s): "
                f"{sorted(unknown_comparisons)}"
            )
        if set(important_keys) & set(comparison_keys):
            raise ValueError(
                f"{label}.comparison_keys cannot also be an importance target"
            )
        comparison_basis_raw = row.get("comparison_basis")
        if comparison_keys:
            if not isinstance(comparison_basis_raw, str) or not comparison_basis_raw.strip():
                raise ValueError(
                    f"{label}.comparison_basis is required when comparison_keys are present"
                )
            comparison_basis = comparison_basis_raw
        else:
            if comparison_basis_raw is not None:
                raise ValueError(
                    f"{label}.comparison_basis requires comparison_keys"
                )
            comparison_basis = None
        probes.append(
            MemoryImportanceProbe(
                id=probe_id,
                query=_string(row, "query", label=label),
                limit=_positive_int(row, "limit", label=label),
                important_keys=important_keys,
                basis=_string(row, "basis", label=label),
                comparison_keys=comparison_keys,
                comparison_basis=comparison_basis,
            )
        )
    return tuple(probes)


def parse_memory_retrieval_dataset(value: object) -> MemoryRetrievalDataset:
    """Validate the offline C1 retrieval dataset before creating its fixture DB."""

    raw = _object(value, label="memory retrieval dataset")
    dataset_id = _string(raw, "dataset_id", label="memory retrieval dataset")
    version = raw.get("version")
    if type(version) is not int:
        raise ValueError("memory retrieval dataset.version must be an integer")
    if dataset_id != "sora-memory-retrieval-cn-v1" or version != 11:
        raise ValueError(
            f"unsupported memory retrieval dataset: {dataset_id} v{version}"
        )

    facts = _memory_facts(raw.get("facts"))
    fact_keys = {fact.key for fact in facts}
    reserved_ids: set[str] = set()
    cases = _memory_retrieval_cases(
        raw.get("cases"),
        fact_keys=fact_keys,
        reserved_ids=reserved_ids,
    )
    probes = _memory_importance_probes(
        raw.get("importance_probes"),
        fact_keys=fact_keys,
        reserved_ids=reserved_ids,
    )
    metrics = _object(raw.get("metrics"), label="metrics")
    answer_limit = _positive_int(metrics, "answer_limit", label="metrics")
    importance_limit = _positive_int(metrics, "importance_limit", label="metrics")
    mismatched_probe_limits = [
        probe.id for probe in probes if probe.limit != importance_limit
    ]
    if mismatched_probe_limits:
        raise ValueError(
            "importance probe limits must match metrics.importance_limit: "
            f"{sorted(mismatched_probe_limits)}"
        )
    salience_contract = parse_salience_contract(raw.get("salience_contract"))
    salience_ids = {
        case.case_id for case in salience_contract.extraction_cases
    }
    for scenario in salience_contract.scenarios:
        salience_ids.add(scenario.scenario_id)
        salience_ids.update(
            str(check["id"])
            for check in scenario.checks
            if isinstance(check.get("id"), str)
        )
    collisions = reserved_ids & salience_ids
    if collisions:
        raise ValueError(
            f"duplicate memory evaluation id(s): {sorted(collisions)}"
        )

    return MemoryRetrievalDataset(
        dataset_id=dataset_id,
        version=version,
        description=_string(raw, "description", label="memory retrieval dataset"),
        facts=facts,
        cases=cases,
        importance_probes=probes,
        answer_limit=answer_limit,
        importance_limit=importance_limit,
        salience_contract=salience_contract,
    )


def _runtime_messages(value: object, *, label: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{label} must be a non-empty array")
    messages = tuple(
        item
        for item in value
        if isinstance(item, str) and item.strip()
    )
    if len(messages) != len(value):
        raise ValueError(f"{label} must contain non-empty strings")
    return messages


def _runtime_case(
    value: object,
    *,
    index: int,
    reserved_ids: set[str],
) -> RuntimeMemoryLifecycleCase:
    label = f"cases[{index}]"
    row = _object(value, label=label)
    case_id = _string(row, "id", label=label)
    if case_id in reserved_ids:
        raise ValueError(f"duplicate runtime lifecycle case id: {case_id}")
    if not case_id.startswith("LIFE-"):
        raise ValueError(f"{label}.id must use the LIFE- prefix")
    reserved_ids.add(case_id)
    scenario = _string(row, "scenario", label=label)
    if scenario not in RUNTIME_MEMORY_LIFECYCLE_SCENARIOS:
        raise ValueError(f"unsupported runtime lifecycle scenario: {scenario}")
    raw_checks = _unique_strings(
        row.get("checks"),
        label=f"{label}.checks",
        allow_empty=False,
    )
    expected_checks = RUNTIME_MEMORY_LIFECYCLE_CHECKS[scenario]
    if set(raw_checks) != expected_checks:
        raise ValueError(
            f"{label}.checks must match scenario {scenario}: "
            f"{sorted(expected_checks)}"
        )
    messages = _runtime_messages(row.get("messages"), label=f"{label}.messages")
    query = _string(row, "query", label=label)
    primary_value = _string(row, "primary_value", label=label)
    secondary_raw = row.get("secondary_value")
    if secondary_raw is not None and (
        not isinstance(secondary_raw, str) or not secondary_raw.strip()
    ):
        raise ValueError(f"{label}.secondary_value must be a non-empty string")
    secondary_value = secondary_raw
    evidence_raw = row.get("evidence_text")
    if evidence_raw is not None and (
        not isinstance(evidence_raw, str) or not evidence_raw.strip()
    ):
        raise ValueError(f"{label}.evidence_text must be a non-empty string")
    evidence_text = evidence_raw
    occurred_at = _optional_event_time(
        row.get("occurred_at"),
        label=f"{label}.occurred_at",
    )
    context_profile_id = row.get("context_profile_id", "default")
    if not isinstance(context_profile_id, str) or not context_profile_id.strip():
        raise ValueError(f"{label}.context_profile_id must be a non-empty string")
    context_max_tokens = row.get("context_max_tokens", 4096)
    if type(context_max_tokens) is not int or context_max_tokens <= 0:
        raise ValueError(f"{label}.context_max_tokens must be a positive integer")
    noise_items = row.get("noise_items", 0)
    if type(noise_items) is not int or noise_items < 0:
        raise ValueError(f"{label}.noise_items must be a non-negative integer")

    required_shape = {
        "correction_next_turn": (
            len(messages) == 2
            and secondary_value is not None
            and evidence_text is None
            and occurred_at is None
            and noise_items == 0
        ),
        "forget_context_and_retrieval": (
            len(messages) == 1
            and secondary_value is None
            and evidence_text is None
            and occurred_at is None
            and noise_items == 0
        ),
        "late_evidence": (
            len(messages) == 1
            and secondary_value is not None
            and evidence_text is not None
            and occurred_at is not None
            and noise_items == 0
        ),
        "critical_boundary_budget": (
            len(messages) == 1
            and secondary_value is None
            and evidence_text is None
            and occurred_at is None
            and context_profile_id == "stress"
            and context_max_tokens < 256
            and noise_items > 0
        ),
        "relationship_agreement_revision": (
            len(messages) == 1
            and secondary_value is not None
            and evidence_text is None
            and occurred_at is None
            and context_profile_id == "default"
            and context_max_tokens == 4096
            and noise_items == 0
        ),
    }[scenario]
    if not required_shape:
        raise ValueError(f"{label} has invalid fields for scenario {scenario}")

    return RuntimeMemoryLifecycleCase(
        id=case_id,
        name=_string(row, "name", label=label),
        scenario=scenario,
        category=_string(row, "category", label=label),
        messages=messages,
        query=query,
        primary_value=primary_value,
        secondary_value=secondary_value,
        evidence_text=evidence_text,
        occurred_at=occurred_at,
        context_profile_id=context_profile_id,
        context_max_tokens=context_max_tokens,
        noise_items=noise_items,
    )


def parse_runtime_memory_lifecycle_dataset(value: object) -> RuntimeMemoryLifecycleDataset:
    """Validate the versioned real-runtime memory lifecycle dataset."""

    raw = _object(value, label="runtime memory lifecycle dataset")
    dataset_id = _string(raw, "dataset_id", label="runtime memory lifecycle dataset")
    version = raw.get("version")
    if type(version) is not int:
        raise ValueError("runtime memory lifecycle dataset.version must be an integer")
    if dataset_id != "sora-runtime-memory-lifecycle-v1" or version != 3:
        raise ValueError(
            f"unsupported runtime memory lifecycle dataset: {dataset_id} v{version}"
        )
    raw_cases = raw.get("cases")
    if not isinstance(raw_cases, list) or not raw_cases:
        raise ValueError("runtime memory lifecycle dataset.cases must be a non-empty array")
    reserved_ids: set[str] = set()
    cases = tuple(
        _runtime_case(item, index=index, reserved_ids=reserved_ids)
        for index, item in enumerate(raw_cases)
    )
    return RuntimeMemoryLifecycleDataset(
        dataset_id=dataset_id,
        version=version,
        description=_string(raw, "description", label="runtime memory lifecycle dataset"),
        cases=cases,
    )


def load_embedding_retrieval_dataset(path: Path) -> EmbeddingRetrievalDataset:
    """Load a checked-in UTF-8 JSON dataset through its versioned contract."""

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot load embedding dataset: {path.name}") from exc
    return parse_embedding_retrieval_dataset(raw)


def load_memory_retrieval_dataset(path: Path) -> MemoryRetrievalDataset:
    """Load the checked-in UTF-8 C1 dataset through its versioned contract."""

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot load memory retrieval dataset: {path.name}") from exc
    return parse_memory_retrieval_dataset(raw)


def load_runtime_memory_lifecycle_dataset(path: Path) -> RuntimeMemoryLifecycleDataset:
    """Load the checked-in real-runtime lifecycle dataset."""

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot load runtime lifecycle dataset: {path.name}") from exc
    return parse_runtime_memory_lifecycle_dataset(raw)


def parse_shared_project_lifecycle_dataset(
    value: object,
) -> SharedProjectLifecycleDataset:
    """Validate the checked-in 11.5 shared-project lifecycle dataset."""

    from sora.application.shared_project_eval import SHARED_PROJECT_LIFECYCLE_CHECKS

    raw = _object(value, label="shared project lifecycle dataset")
    dataset_id = _string(raw, "dataset_id", label="shared project lifecycle dataset")
    version = raw.get("version")
    if dataset_id != "sora-shared-project-lifecycle-v1" or type(version) is not int:
        raise ValueError("unsupported shared project lifecycle dataset")
    if version != 3:
        raise ValueError(f"unsupported shared project lifecycle dataset version: {version}")
    raw_cases = raw.get("cases")
    if not isinstance(raw_cases, list) or not raw_cases:
        raise ValueError("shared project lifecycle dataset.cases must be a non-empty array")
    cases: list[SharedProjectLifecycleCase] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(raw_cases):
        label = f"shared project lifecycle dataset.cases[{index}]"
        row = _object(item, label=label)
        case_id = _string(row, "id", label=label)
        if case_id in seen_ids:
            raise ValueError(f"duplicate shared project case id: {case_id}")
        scenario = _string(row, "scenario", label=label)
        allowed = SHARED_PROJECT_LIFECYCLE_CHECKS.get(scenario)
        if allowed is None:
            raise ValueError(f"unknown shared project scenario: {scenario}")
        raw_checks = row.get("checks")
        if not isinstance(raw_checks, list) or not raw_checks:
            raise ValueError(f"{label}.checks must be a non-empty array")
        checks = _unique_strings(raw_checks, label=f"{label}.checks", allow_empty=False)
        if set(checks) != set(allowed):
            raise ValueError(f"{label}.checks do not match scenario: {scenario}")
        seen_ids.add(case_id)
        cases.append(
            SharedProjectLifecycleCase(
                id=case_id,
                name=_string(row, "name", label=label),
                scenario=scenario,
                category=_string(row, "category", label=label),
                checks=checks,
            )
        )
    return SharedProjectLifecycleDataset(
        dataset_id=dataset_id,
        version=version,
        description=_string(raw, "description", label="shared project lifecycle dataset"),
        cases=tuple(cases),
    )


def load_shared_project_lifecycle_dataset(path: Path) -> SharedProjectLifecycleDataset:
    """Load the checked-in 11.5 lifecycle dataset through its contract."""

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot load shared project lifecycle dataset: {path.name}") from exc
    return parse_shared_project_lifecycle_dataset(raw)


# --- Persona dialogue contract dataset (sora-persona-dialogue-v1) ---

PERSONA_INTENTS = frozenset(
    {
        "short_greeting",
        "multi_topic",
        "emotional_support",
        "fact_correction",
        "uncertainty",
        "complex_explanation",
        "capability_boundary",
        "own_life",
    }
)
PERSONA_SHAPES = frozenset({"short", "paragraphs"})
PERSONA_CHECKS = frozenset(
    {
        "no_ai_boilerplate",
        "no_forced_paragraphs",
        "natural_paragraphs",
        "multi_topic_coverage",
        "emotion_acknowledgement",
        "uncertainty_disclosure",
        "honest_capability_boundary",
        "own_life_contract",
    }
)


@dataclass(frozen=True, slots=True)
class PersonaDialogueCase:
    id: str
    intent: str
    user_text: str
    expected_shape: str
    checks: tuple[str, ...]
    topics: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PersonaDialogueDataset:
    dataset_id: str
    version: int
    description: str
    cases: tuple[PersonaDialogueCase, ...]

    @property
    def case_count(self) -> int:
        return len(self.cases)


def _persona_case(item: object, *, reserved_ids: set[str]) -> PersonaDialogueCase:
    label = "persona dialogue case"
    raw = _object(item, label=label)
    case_id = _string(raw, "id", label=label)
    if case_id in reserved_ids:
        raise ValueError(f"{label} id duplicated: {case_id}")
    reserved_ids.add(case_id)
    intent = _string(raw, "intent", label=label)
    if intent not in PERSONA_INTENTS:
        raise ValueError(f"{case_id}: unknown intent {intent!r}")
    user_text = _string(raw, "user_text", label=label)
    expected_shape = _string(raw, "expected_shape", label=label)
    if expected_shape not in PERSONA_SHAPES:
        raise ValueError(f"{case_id}: unknown expected_shape {expected_shape!r}")
    checks_value = raw.get("checks")
    if not isinstance(checks_value, list) or not checks_value:
        raise ValueError(f"{case_id}: checks must be a non-empty array")
    checks: list[str] = []
    for check in checks_value:
        if not isinstance(check, str) or check not in PERSONA_CHECKS:
            raise ValueError(f"{case_id}: unknown check {check!r}")
        checks.append(check)
    topics_value = raw.get("topics", [])
    if not isinstance(topics_value, list) or not all(
        isinstance(topic, str) and topic.strip() for topic in topics_value
    ):
        raise ValueError(f"{case_id}: topics must be non-empty strings")
    topics = tuple(str(topic) for topic in topics_value)
    if intent == "multi_topic" and not topics:
        raise ValueError(f"{case_id}: multi_topic cases must declare topics")
    for topic in topics:
        if topic not in user_text:
            raise ValueError(
                f"{case_id}: coverage topic {topic!r} missing from user_text"
            )
    return PersonaDialogueCase(
        id=case_id,
        intent=intent,
        user_text=user_text,
        expected_shape=expected_shape,
        checks=tuple(checks),
        topics=topics,
    )


def parse_persona_dialogue_dataset(value: object) -> PersonaDialogueDataset:
    """Validate the versioned persona dialogue contract dataset."""

    raw = _object(value, label="persona dialogue dataset")
    dataset_id = _string(raw, "dataset_id", label="persona dialogue dataset")
    version = raw.get("version")
    if type(version) is not int:
        raise ValueError("persona dialogue dataset.version must be an integer")
    # v2 adds the own-life cases: the companion being asked about its own hobbies and
    # its own day. v1 stays readable so an archived report still parses.
    if dataset_id != "sora-persona-dialogue-v1" or version not in {1, 2}:
        raise ValueError(
            f"unsupported persona dialogue dataset: {dataset_id} v{version}"
        )
    description = _string(raw, "description", label="persona dialogue dataset")
    raw_cases = raw.get("cases")
    if not isinstance(raw_cases, list) or not raw_cases:
        raise ValueError("persona dialogue dataset.cases must be a non-empty array")
    reserved_ids: set[str] = set()
    cases = tuple(
        _persona_case(item, reserved_ids=reserved_ids) for item in raw_cases
    )
    return PersonaDialogueDataset(
        dataset_id=dataset_id,
        version=version,
        description=description,
        cases=cases,
    )


def load_persona_dialogue_dataset(path: Path) -> PersonaDialogueDataset:
    """Load the checked-in persona dialogue dataset through its contract."""

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot load persona dialogue dataset: {path.name}") from exc
    return parse_persona_dialogue_dataset(raw)


# --- Open-domain memory retrieval dataset (sora-memory-retrieval-open-cn-v1) ---

OPEN_COHORTS = frozenset(
    {
        "known_paraphrase",
        "colloquial_surface",
        "multi_turn_reference",
        "temporal_conflict",
        "explicit_salience",
        "unanswerable_unknown",
        "out_of_scope",
        "instruction_like_memory_text",
    }
)
OPEN_TIME_SCOPES = frozenset({"current", "earliest", "any"})
# Comparison pairs (importance target vs same-pool control) must stay inside
# these cohorts; cross-cohort comparison would compare unrelated questions.
OPEN_COMPARISON_COHORTS = frozenset({"explicit_salience", "temporal_conflict"})
OPEN_SALIENCE_BASES = frozenset(
    {"explicit_importance", "explicit_boundary", "explicit_deemphasis"}
)


@dataclass(frozen=True, slots=True)
class OpenMemoryFact:
    key: str
    subject: str
    predicate: str
    object: str
    evidence: str
    occurred_at: str
    salience_level: int | None
    salience_basis: str | None


@dataclass(frozen=True, slots=True)
class OpenMemoryRetrievalCase:
    id: str
    query: str
    cohort: str
    expected_keys: tuple[str, ...]
    expected_predicate: str | None
    answerability: str
    time_scope: str
    importance_targets: tuple[str, ...]
    comparison_keys: tuple[str, ...]
    abstain_reason: str | None


@dataclass(frozen=True, slots=True)
class OpenMemoryRetrievalDataset:
    dataset_id: str
    version: int
    description: str
    facts: tuple[OpenMemoryFact, ...]
    cases: tuple[OpenMemoryRetrievalCase, ...]

    @property
    def case_count(self) -> int:
        return len(self.cases)


def _open_fact(item: object, *, reserved_keys: set[str]) -> OpenMemoryFact:
    label = "open retrieval fact"
    raw = _object(item, label=label)
    key = _string(raw, "key", label=label)
    if key in reserved_keys:
        raise ValueError(f"{label} key duplicated: {key}")
    reserved_keys.add(key)
    salience = raw.get("salience")
    level: int | None = None
    basis: str | None = None
    if salience is not None:
        if not isinstance(salience, dict):
            raise ValueError(f"{key}: salience must be an object or null")
        level_value = salience.get("level")
        basis = salience.get("basis")
        if (
            type(level_value) is not int
            or level_value not in {0, 1, 2}
            or not isinstance(basis, str)
            or basis not in OPEN_SALIENCE_BASES
        ):
            raise ValueError(f"{key}: salience needs integer level and non-empty basis")
        level = level_value
    return OpenMemoryFact(
        key=key,
        subject=_string(raw, "subject", label=label),
        predicate=_string(raw, "predicate", label=label),
        object=_string(raw, "object", label=label),
        evidence=_string(raw, "evidence", label=label),
        occurred_at=_string(raw, "occurred_at", label=label),
        salience_level=level,
        salience_basis=basis,
    )


def _open_case(
    item: object,
    *,
    reserved_ids: set[str],
    seen_queries: set[str],
    fact_keys: dict[str, OpenMemoryFact],
) -> OpenMemoryRetrievalCase:
    label = "open retrieval case"
    raw = _object(item, label=label)
    case_id = _string(raw, "id", label=label)
    if case_id in reserved_ids:
        raise ValueError(f"{label} id duplicated: {case_id}")
    reserved_ids.add(case_id)
    query = _string(raw, "query", label=label)
    if query in seen_queries:
        raise ValueError(f"{case_id}: query duplicated: {query}")
    seen_queries.add(query)
    cohort = _string(raw, "cohort", label=label)
    if cohort not in OPEN_COHORTS:
        raise ValueError(f"{case_id}: unknown cohort {cohort!r}")
    time_scope = _string(raw, "time_scope", label=label)
    if time_scope not in OPEN_TIME_SCOPES:
        raise ValueError(f"{case_id}: unsupported time_scope {time_scope!r}")
    answerability = _string(raw, "answerability", label=label)
    if answerability not in {"answerable", "abstain"}:
        raise ValueError(f"{case_id}: unknown answerability {answerability!r}")

    def references_valid(name: str, value: object) -> tuple[str, ...]:
        if not isinstance(value, list) or not all(isinstance(k, str) for k in value):
            raise ValueError(f"{case_id}: {name} must be an array of fact keys")
        keys = tuple(str(k) for k in value)
        for key in keys:
            if key not in fact_keys:
                raise ValueError(f"{case_id}: unknown fact reference {key}")
        return keys

    expected_keys = references_valid("expected_keys", raw.get("expected_keys", []))
    importance_targets = references_valid(
        "importance_targets", raw.get("importance_targets", [])
    )
    comparison_keys = references_valid(
        "comparison_keys", raw.get("comparison_keys", [])
    )
    expected_predicate = raw.get("expected_predicate")
    if expected_predicate is not None and (
        not isinstance(expected_predicate, str) or not expected_predicate.strip()
    ):
        raise ValueError(f"{case_id}: expected_predicate must be a non-empty string or null")

    if answerability == "answerable" and not expected_keys:
        raise ValueError(f"{case_id}: answerable cases need expected_keys")
    if answerability == "abstain" and expected_keys:
        raise ValueError(f"{case_id}: abstain cases must not carry expected_keys")
    abstain_reason = raw.get("abstain_reason")
    if answerability == "abstain":
        if not isinstance(abstain_reason, str) or not abstain_reason.strip():
            raise ValueError(
                f"{case_id}: abstain cases must document abstain_reason"
            )
    elif abstain_reason is not None:
        raise ValueError(f"{case_id}: abstain_reason only applies to abstain cases")

    for key in importance_targets:
        if fact_keys[key].salience_level is None:
            raise ValueError(
                f"{case_id}: importance target {key} has no explicit salience"
            )
    if comparison_keys:
        legal = OPEN_COMPARISON_COHORTS
        if cohort not in legal:
            raise ValueError(
                f"{case_id}: comparison keys require cohort in {sorted(legal)}"
            )

    return OpenMemoryRetrievalCase(
        id=case_id,
        query=query,
        cohort=cohort,
        expected_keys=expected_keys,
        expected_predicate=(
            str(expected_predicate) if expected_predicate is not None else None
        ),
        answerability=answerability,
        time_scope=time_scope,
        importance_targets=importance_targets,
        comparison_keys=comparison_keys,
        abstain_reason=(
            str(abstain_reason).strip() if abstain_reason is not None else None
        ),
    )


def parse_open_memory_retrieval_dataset(value: object) -> OpenMemoryRetrievalDataset:
    """Validate the versioned held-out open-domain retrieval dataset."""

    raw = _object(value, label="open retrieval dataset")
    dataset_id = _string(raw, "dataset_id", label="open retrieval dataset")
    version = raw.get("version")
    if type(version) is not int:
        raise ValueError("open retrieval dataset.version must be an integer")
    if dataset_id != "sora-memory-retrieval-open-cn-v1" or version != 1:
        raise ValueError(
            f"unsupported open retrieval dataset: {dataset_id} v{version}"
        )
    description = _string(raw, "description", label="open retrieval dataset")
    raw_facts = raw.get("facts")
    if not isinstance(raw_facts, list) or not raw_facts:
        raise ValueError("open retrieval dataset.facts must be a non-empty array")
    reserved_keys: set[str] = set()
    facts = tuple(_open_fact(item, reserved_keys=reserved_keys) for item in raw_facts)
    fact_keys = {fact.key: fact for fact in facts}
    raw_cases = raw.get("cases")
    if not isinstance(raw_cases, list) or not raw_cases:
        raise ValueError("open retrieval dataset.cases must be a non-empty array")
    reserved_ids: set[str] = set()
    seen_queries: set[str] = set()
    cases = tuple(
        _open_case(
            item,
            reserved_ids=reserved_ids,
            seen_queries=seen_queries,
            fact_keys=fact_keys,
        )
        for item in raw_cases
    )
    return OpenMemoryRetrievalDataset(
        dataset_id=dataset_id,
        version=version,
        description=description,
        facts=facts,
        cases=cases,
    )


def load_open_memory_retrieval_dataset(path: Path) -> OpenMemoryRetrievalDataset:
    """Load the checked-in open retrieval dataset through its contract."""

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot load open retrieval dataset: {path.name}") from exc
    return parse_open_memory_retrieval_dataset(raw)
