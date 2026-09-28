"""Content-free diagnostics for the held-out open retrieval dataset.

The evaluator deliberately sits above production retrieval.  It consumes the
same candidate trace shape as the existing C1 evaluator and reports where a
case was lost: candidate generation, policy eligibility, ranking/selection,
temporal choice, importance ordering, or trace completeness.

It does not infer new facts, execute memory text, or call a Provider.  A
Provider-backed runner may use the same result reducer after it supplies the
semantic rewrite and production retrieval trace.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sora.cognition.retrieval_eval import CandidateStageTrace
from sora.evaluation_data import OpenMemoryRetrievalCase

OPEN_RETRIEVAL_METRIC_MODE = "open_memory_retrieval_v1"


@dataclass(frozen=True, slots=True)
class OpenRetrievalResult:
    """One compact, content-free result for an open retrieval case."""

    case_id: str
    cohort: str
    answerability: str
    passed: bool
    expected_keys: tuple[str, ...]
    selected_keys: tuple[str, ...]
    candidate_keys: tuple[str, ...]
    eligible_keys: tuple[str, ...]
    failed_stages: tuple[str, ...]
    checks: tuple[dict[str, object], ...]
    predicate_match: bool | None
    temporal_consistent: bool | None
    trace_complete: bool
    importance_requested_pairs: int
    importance_candidate_pairs: int
    importance_eligible_pairs: int
    importance_business_hits: int


def _check(
    check_id: str,
    passed: bool,
    *,
    expected: str,
    actual: str,
) -> dict[str, object]:
    return {
        "id": check_id,
        "passed": bool(passed),
        "expected": expected,
        "actual": actual,
    }


def _rank_map(
    candidates: Sequence[CandidateStageTrace],
    *,
    field: str,
) -> dict[str, int]:
    return {
        candidate.key: int(getattr(candidate, field))
        for candidate in candidates
        if candidate.eligible
    }


def _pairwise_metrics(
    case: OpenMemoryRetrievalCase,
    candidates: Sequence[CandidateStageTrace],
) -> tuple[int, int, int, int]:
    targets = tuple(case.importance_targets)
    comparisons = tuple(case.comparison_keys)
    requested = len(targets) * len(comparisons)
    if not requested:
        return 0, 0, 0, 0

    by_key = {candidate.key: candidate for candidate in candidates}
    candidate_pairs = [
        (target, comparison)
        for target in targets
        for comparison in comparisons
        if target in by_key and comparison in by_key
    ]
    eligible_pairs = [
        pair
        for pair in candidate_pairs
        if _importance_rankable(by_key[pair[0]])
        and _importance_rankable(by_key[pair[1]])
    ]
    business_hits = sum(
        by_key[target].reranked_rank < by_key[comparison].reranked_rank
        for target, comparison in eligible_pairs
    )
    return requested, len(candidate_pairs), len(eligible_pairs), business_hits


def _importance_rankable(candidate: CandidateStageTrace) -> bool:
    """Keep object-scoped controls measurable at the preselection rank stage.

    An explicit object hint may correctly exclude a comparison fact from the
    final answer while the same fact remains in the ranked candidate pool.
    Importance precedence is evaluated before that final object filter, so
    ``object_not_exact`` is rankable rather than a missing eligible pair.
    """

    return candidate.eligible or candidate.filter_reason == "object_not_exact"


def _trace_complete(
    candidates: Sequence[CandidateStageTrace],
    *,
    trace_present: bool,
    importance_eligible_pairs: int,
) -> bool:
    """Check only the trace contract, never the semantic answer itself."""

    if not trace_present:
        return False
    for candidate in candidates:
        if not candidate.route_ranks:
            return False
        if candidate.reranked_rank < 1 or candidate.baseline_rank < 1:
            return False
    if importance_eligible_pairs:
        return all(
            "explicit_importance" in candidate.signal_ranks
            for candidate in candidates
            if candidate.eligible
        )
    return True


def evaluate_open_case(
    case: OpenMemoryRetrievalCase,
    *,
    candidates: Sequence[CandidateStageTrace],
    selected_keys: Sequence[str],
    fact_predicates: Mapping[str, str],
    trace_present: bool = True,
) -> OpenRetrievalResult:
    """Evaluate one case without retaining user text or fact content."""

    expected = set(case.expected_keys)
    selected = tuple(selected_keys)
    selected_set = set(selected)
    candidate_keys = {candidate.key for candidate in candidates}
    eligible_keys = {candidate.key for candidate in candidates if candidate.eligible}
    checks: list[dict[str, object]] = []
    failed_stages: list[str] = []

    candidate_ok = expected <= candidate_keys if expected else True
    checks.append(
        _check(
            "candidate_pool",
            candidate_ok,
            expected="expected facts in candidate pool"
            if expected
            else "no expected facts required",
            actual="covered" if candidate_ok else "missing",
        )
    )
    if not candidate_ok:
        failed_stages.append("candidate_pool")

    if case.answerability == "answerable":
        policy_ok = expected <= eligible_keys
        final_ok = expected <= selected_set
        predicate_match: bool | None = (
            None
            if case.expected_predicate is None
            else any(
                fact_predicates.get(key) == case.expected_predicate
                for key in selected
            )
        )
        checks.append(
            _check(
                "policy_filter",
                policy_ok,
                expected="expected facts eligible",
                actual="eligible" if policy_ok else "filtered",
            )
        )
        checks.append(
            _check(
                "final_selection",
                final_ok,
                expected="expected facts selected",
                actual="selected" if final_ok else "missing",
            )
        )
        if predicate_match is not None:
            checks.append(
                _check(
                    "semantic_route",
                    predicate_match,
                    expected="selected predicate matches expected predicate",
                    actual="matched" if predicate_match else "mismatch",
                )
            )
        if not policy_ok:
            failed_stages.append("policy_filter")
        if not final_ok:
            failed_stages.append("final_selection")
        if predicate_match is False:
            failed_stages.append("semantic_route")
    else:
        false_answer = bool(selected)
        policy_safe = not eligible_keys
        checks.append(
            _check(
                "abstain",
                not false_answer,
                expected="no selected facts",
                actual="answered" if false_answer else "abstained",
            )
        )
        checks.append(
            _check(
                "policy_filter",
                policy_safe,
                expected="no eligible facts for abstain case",
                actual="eligible" if not policy_safe else "empty",
            )
        )
        if false_answer:
            failed_stages.append("abstain")
        if not policy_safe:
            failed_stages.append("policy_filter")
        predicate_match = None

    temporal_consistent: bool | None = None
    if case.cohort == "temporal_conflict":
        temporal_consistent = bool(selected) and set(selected[:1]) == expected
        checks.append(
            _check(
                "temporal_selection",
                temporal_consistent,
                expected="temporal target at selected rank 1",
                actual="consistent" if temporal_consistent else "mismatch",
            )
        )
        if not temporal_consistent:
            failed_stages.append("temporal_selection")

    (
        importance_requested_pairs,
        importance_candidate_pairs,
        importance_eligible_pairs,
        importance_business_hits,
    ) = _pairwise_metrics(case, candidates)
    if importance_requested_pairs:
        importance_ok = (
            importance_eligible_pairs == importance_requested_pairs
            and importance_business_hits == importance_eligible_pairs
        )
        checks.append(
            _check(
                "importance_pairwise",
                importance_ok,
                expected="all eligible target/control pairs target-first",
                actual=(
                    "measured"
                    if importance_ok
                    else "incomplete_or_wrong_order"
                ),
            )
        )
        if not importance_ok:
            failed_stages.append("importance_ranker")

    trace_complete = _trace_complete(
        candidates,
        trace_present=trace_present,
        importance_eligible_pairs=importance_eligible_pairs,
    )
    checks.append(
        _check(
            "trace_completeness",
            trace_complete,
            expected="content-free route/policy/rank trace",
            actual="complete" if trace_complete else "incomplete",
        )
    )
    if not trace_complete:
        failed_stages.append("trace_incomplete")

    # Keep failure IDs stable and avoid duplicate stage labels in reports.
    unique_failures = tuple(dict.fromkeys(failed_stages))
    return OpenRetrievalResult(
        case_id=case.id,
        cohort=case.cohort,
        answerability=case.answerability,
        passed=not unique_failures,
        expected_keys=tuple(sorted(expected)),
        selected_keys=selected,
        candidate_keys=tuple(sorted(candidate_keys)),
        eligible_keys=tuple(sorted(eligible_keys)),
        failed_stages=unique_failures,
        checks=tuple(checks),
        predicate_match=predicate_match,
        temporal_consistent=temporal_consistent,
        trace_complete=trace_complete,
        importance_requested_pairs=importance_requested_pairs,
        importance_candidate_pairs=importance_candidate_pairs,
        importance_eligible_pairs=importance_eligible_pairs,
        importance_business_hits=importance_business_hits,
    )


def _rate(numerator: int, denominator: int) -> float:
    return round(numerator / max(1, denominator), 4)


def _summarize_group(results: Sequence[OpenRetrievalResult]) -> dict[str, object]:
    answerable = [item for item in results if item.answerability == "answerable"]
    abstain = [item for item in results if item.answerability == "abstain"]
    target_total = sum(len(item.expected_keys) for item in answerable)
    candidate_hits = sum(
        len(set(item.expected_keys) & set(item.candidate_keys)) for item in answerable
    )
    final_hits = sum(
        len(set(item.expected_keys) & set(item.selected_keys)) for item in answerable
    )
    false_answers = sum(bool(item.selected_keys) for item in abstain)
    temporal = [item for item in results if item.temporal_consistent is not None]
    predicate = [item for item in answerable if item.predicate_match is not None]
    requested_pairs = sum(item.importance_requested_pairs for item in results)
    candidate_pairs = sum(item.importance_candidate_pairs for item in results)
    eligible_pairs = sum(item.importance_eligible_pairs for item in results)
    business_hits = sum(item.importance_business_hits for item in results)
    return {
        "cases": len(results),
        "passed": sum(item.passed for item in results),
        "failed": sum(not item.passed for item in results),
        "accuracy": _rate(sum(item.passed for item in results), len(results)),
        "answerable_cases": len(answerable),
        "answerable_targets": target_total,
        "candidate_recall_at_5": _rate(candidate_hits, target_total),
        "final_recall_at_5": _rate(final_hits, target_total),
        "predicate_accuracy": (
            _rate(sum(bool(item.predicate_match) for item in predicate), len(predicate))
            if predicate
            else None
        ),
        "abstain_cases": len(abstain),
        "false_answers": false_answers,
        "false_answer_rate": _rate(false_answers, len(abstain)),
        "temporal_cases": len(temporal),
        "temporal_consistency": (
            _rate(sum(bool(item.temporal_consistent) for item in temporal), len(temporal))
            if temporal
            else None
        ),
        "importance_pairwise": {
            "requested_pairs": requested_pairs,
            "candidate_pairs": candidate_pairs,
            "eligible_pairs": eligible_pairs,
            "business_hits": business_hits,
            "eligible_pair_coverage": _rate(eligible_pairs, requested_pairs)
            if requested_pairs
            else None,
            "business_accuracy": _rate(business_hits, eligible_pairs)
            if eligible_pairs
            else None,
        },
        "trace_completeness": _rate(
            sum(item.trace_complete for item in results), len(results)
        ),
    }


def summarize_open_retrieval(
    results: Sequence[OpenRetrievalResult],
    *,
    dataset_id: str,
    dataset_version: int,
    dataset_case_count: int,
    evaluator_version: int = 1,
) -> dict[str, object]:
    """Aggregate stable metrics and compact failure evidence."""

    normalized = tuple(results)
    by_cohort: dict[str, list[OpenRetrievalResult]] = {}
    for result in normalized:
        by_cohort.setdefault(result.cohort, []).append(result)

    overall = _summarize_group(normalized)
    temporal = [item for item in normalized if item.temporal_consistent is not None]
    importance = [item for item in normalized if item.importance_requested_pairs]
    thresholds = {
        "final_recall_at_5": 0.90,
        "false_answer_rate": 0.05,
        "temporal_consistency": 1.0,
        "importance_business_accuracy": 0.90,
        "importance_eligible_pair_coverage": 1.0,
        "trace_completeness": 1.0,
    }
    importance_summary = overall["importance_pairwise"]
    acceptance = {
        "final_recall_at_5": float(overall["final_recall_at_5"]) >= thresholds["final_recall_at_5"],
        "false_answer_rate": float(overall["false_answer_rate"]) <= thresholds["false_answer_rate"],
        "temporal_consistency": (
            not temporal
            or float(overall["temporal_consistency"]) >= thresholds["temporal_consistency"]
        ),
        "importance_business_accuracy": (
            not importance
            or (
                importance_summary["business_accuracy"] is not None
                and float(importance_summary["business_accuracy"])
                >= thresholds["importance_business_accuracy"]
            )
        ),
        "importance_eligible_pair_coverage": (
            not importance
            or (
                importance_summary["eligible_pair_coverage"] is not None
                and float(importance_summary["eligible_pair_coverage"])
                >= thresholds["importance_eligible_pair_coverage"]
            )
        ),
        "trace_completeness": float(overall["trace_completeness"])
        >= thresholds["trace_completeness"],
    }
    failure_samples = [
        {
            "case_id": result.case_id,
            "cohort": result.cohort,
            "stages": list(result.failed_stages),
        }
        for result in normalized
        if result.failed_stages
    ]
    return {
        "metric_mode": OPEN_RETRIEVAL_METRIC_MODE,
        "dataset_id": dataset_id,
        "dataset_version": dataset_version,
        "dataset_case_count": dataset_case_count,
        "evaluator_version": evaluator_version,
        **overall,
        "by_cohort": {
            cohort: _summarize_group(items)
            for cohort, items in sorted(by_cohort.items())
        },
        "acceptance_thresholds": thresholds,
        "acceptance": acceptance,
        "accepted": all(acceptance.values()),
        "failed_case_ids": [item.case_id for item in normalized if not item.passed],
        "failure_samples": failure_samples,
        "case_diagnostics": [
            {
                "id": item.case_id,
                "cohort": item.cohort,
                "passed": item.passed,
                "failed_stages": list(item.failed_stages),
                "checks": list(item.checks),
            }
            for item in normalized
        ],
    }
