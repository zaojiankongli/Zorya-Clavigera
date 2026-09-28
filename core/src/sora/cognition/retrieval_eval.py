"""Stage-level diagnostics for labeled retrieval evaluations.

This module consumes the retrieval trace contract, not live providers. It keeps
candidate generation, policy eligibility, rank ordering, final selection, and
abstention observable as separate layers.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

EVALUATION_LAYERS = frozenset(
    {"candidate_pool", "fts_route", "policy_filter", "ranker", "final_selection", "abstain"}
)


@dataclass(frozen=True, slots=True)
class CandidateStageTrace:
    key: str
    route_ranks: Mapping[str, int]
    eligible: bool
    filter_reason: str | None
    baseline_rank: int
    reranked_rank: int
    selected_rank: int | None
    signal_ranks: Mapping[str, int] = field(default_factory=dict)
    salience_present: bool = False
    salience_level: int = 0
    salience_basis: str | None = None
    salience_status: str | None = None

    def __post_init__(self) -> None:
        if not self.key:
            raise ValueError("candidate trace key cannot be empty")
        if self.baseline_rank < 1 or self.reranked_rank < 1:
            raise ValueError("candidate ranks must be positive")
        if self.selected_rank is not None and self.selected_rank < 1:
            raise ValueError("selected rank must be positive when present")
        if any(not route or rank < 1 for route, rank in self.route_ranks.items()):
            raise ValueError("route ranks require a route name and positive rank")
        if type(self.salience_present) is not bool:
            raise ValueError("salience presence must be boolean")
        if type(self.salience_level) is not int or not 0 <= self.salience_level <= 2:
            raise ValueError("salience level must be an integer from 0 to 2")
        if not self.salience_present and (
            self.salience_level != 0
            or self.salience_basis is not None
            or self.salience_status is not None
        ):
            raise ValueError("absent salience cannot carry a level, basis, or status")
        if self.salience_present and (
            not self.salience_basis or not self.salience_status
        ):
            raise ValueError("present salience requires a basis and status")


@dataclass(frozen=True, slots=True)
class StageOrderExpectation:
    """A data-declared pairwise order check over one retrieval trace stage."""

    stage: str
    before_key: str
    after_key: str

    def __post_init__(self) -> None:
        if not self.stage or self.stage != self.stage.strip():
            raise ValueError("stage order expectation requires a normalized stage")
        if self.stage not in {"baseline", "reranked", "selected"}:
            kind, separator, name = self.stage.partition(":")
            if (
                not separator
                or kind not in {"route", "signal"}
                or not name
                or name != name.strip()
                or any(character.isspace() for character in name)
            ):
                raise ValueError(f"unsupported stage order expectation: {self.stage}")
        if not self.before_key or not self.after_key:
            raise ValueError("stage order expectation requires two candidate keys")
        if self.before_key == self.after_key:
            raise ValueError("stage order expectation keys must be different")


@dataclass(frozen=True, slots=True)
class RetrievalCaseTrace:
    case_id: str
    answer_limit: int
    evaluation_layers: frozenset[str]
    expected_keys: frozenset[str]
    selected_keys: tuple[str, ...]
    candidates: tuple[CandidateStageTrace, ...]
    stage_order_expectations: tuple[StageOrderExpectation, ...] = ()

    def __post_init__(self) -> None:
        if self.answer_limit < 1:
            raise ValueError("retrieval answer limit must be positive")
        unknown = self.evaluation_layers - EVALUATION_LAYERS
        if unknown:
            raise ValueError(f"unknown retrieval evaluation layers: {sorted(unknown)}")
        keys = [candidate.key for candidate in self.candidates]
        if len(keys) != len(set(keys)):
            raise ValueError("candidate keys must be unique within a trace")


def _candidate_rank_for_stage(
    candidate: CandidateStageTrace | None, stage: str
) -> int | None:
    if candidate is None:
        return None
    if stage == "baseline":
        return candidate.baseline_rank if candidate.eligible else None
    if stage == "reranked":
        return candidate.reranked_rank if candidate.eligible else None
    if stage == "selected":
        return candidate.selected_rank
    kind, _, name = stage.partition(":")
    if kind == "signal":
        return candidate.signal_ranks.get(name) if candidate.eligible else None
    if kind == "route":
        return candidate.route_ranks.get(name)
    return None


def evaluate_stage_order_expectations(
    candidates: Sequence[CandidateStageTrace],
    expectations: Sequence[StageOrderExpectation],
) -> list[dict[str, object]]:
    """Resolve declarative candidate order checks against one retrieval trace."""

    by_key = {candidate.key: candidate for candidate in candidates}
    results: list[dict[str, object]] = []
    for expectation in expectations:
        before_rank = _candidate_rank_for_stage(
            by_key.get(expectation.before_key), expectation.stage
        )
        after_rank = _candidate_rank_for_stage(
            by_key.get(expectation.after_key), expectation.stage
        )
        results.append(
            {
                "stage": expectation.stage,
                "before_key": expectation.before_key,
                "after_key": expectation.after_key,
                "before_rank": before_rank,
                "after_rank": after_rank,
                "passed": (
                    before_rank is not None
                    and after_rank is not None
                    and before_rank < after_rank
                ),
            }
        )
    return results


@dataclass(frozen=True, slots=True)
class ImportanceProbeTrace:
    probe_id: str
    limit: int
    important_keys: frozenset[str]
    selected_keys: tuple[str, ...]
    candidates: tuple[CandidateStageTrace, ...]
    signal_name: str = "explicit_importance"
    comparison_keys: frozenset[str] = frozenset()
    cohort: str = "default"

    def __post_init__(self) -> None:
        if not self.signal_name:
            raise ValueError("importance probe signal name cannot be empty")
        if not self.cohort or self.cohort != self.cohort.strip():
            raise ValueError("importance probe cohort must be a non-empty normalized name")
        if self.limit < 1:
            raise ValueError("importance probe limit must be positive")
        if not self.important_keys:
            raise ValueError("importance probes require at least one target")
        keys = [candidate.key for candidate in self.candidates]
        if len(keys) != len(set(keys)):
            raise ValueError("candidate keys must be unique within a probe")
        if self.important_keys & self.comparison_keys:
            raise ValueError("importance targets cannot also be comparison candidates")


@dataclass(frozen=True, slots=True)
class PrefetchComparisonTrace:
    comparison_id: str
    route: str
    candidate_limit: int
    expected_keys: frozenset[str]
    baseline_candidate_keys: frozenset[str]
    salience_candidate_keys: frozenset[str]
    baseline_route_ranks: Mapping[str, int]
    salience_route_ranks: Mapping[str, int]
    baseline_selected_keys: tuple[str, ...]
    salience_selected_keys: tuple[str, ...]
    baseline_policy: str = "neutral"
    salience_policy: str = "salience_aware"

    def __post_init__(self) -> None:
        if not self.comparison_id or not self.route:
            raise ValueError("prefetch comparison requires an id and route")
        if self.candidate_limit < 1:
            raise ValueError("prefetch candidate limit must be positive")
        candidate_counts = (
            len(self.baseline_candidate_keys),
            len(self.salience_candidate_keys),
        )
        if max(candidate_counts) > self.candidate_limit:
            raise ValueError("route candidate sets cannot exceed their bounded prefetch limit")
        if not self.expected_keys:
            raise ValueError("prefetch comparisons require at least one target")
        if not self.baseline_policy or not self.salience_policy:
            raise ValueError("prefetch policy names cannot be empty")
        ranks = (*self.baseline_route_ranks.values(), *self.salience_route_ranks.values())
        if any(rank < 1 for rank in ranks):
            raise ValueError("route ranks must be positive")
        if any(rank > self.candidate_limit for rank in ranks):
            raise ValueError("route ranks cannot exceed the bounded prefetch limit")


def _rate(hits: int, targets: int) -> float:
    return round(hits / max(1, targets), 4)


def _optional_rate(hits: int, targets: int) -> float | None:
    return round(hits / targets, 4) if targets else None


def _pairwise_coverage_status(
    requested_pairs: int,
    candidate_pairs: int,
    eligible_pairs: int,
    signal_ranked_pairs: int,
) -> str:
    if requested_pairs == 0:
        return "unconfigured"
    if candidate_pairs == 0:
        return "no_candidate_pairs"
    if eligible_pairs == 0:
        return "no_eligible_pairs"
    if signal_ranked_pairs < eligible_pairs:
        return "signal_incomplete"
    return "measured"


def _eligible_order(
    candidates: Sequence[CandidateStageTrace], rank_field: str
) -> list[CandidateStageTrace]:
    return sorted(
        (candidate for candidate in candidates if candidate.eligible),
        key=lambda candidate: getattr(candidate, rank_field),
    )


def _first_hit_rank(
    order: Sequence[CandidateStageTrace], expected: frozenset[str]
) -> int | None:
    return next(
        (rank for rank, candidate in enumerate(order, start=1) if candidate.key in expected),
        None,
    )


def _reciprocal_rank(rank: int | None) -> float:
    return 0.0 if rank is None else 1.0 / rank


def _salience_summary(candidate: CandidateStageTrace) -> dict[str, object]:
    return {
        "present": candidate.salience_present,
        "level": candidate.salience_level,
        "basis": candidate.salience_basis,
        "status": candidate.salience_status,
    }


def _candidate_detail(candidate: CandidateStageTrace) -> dict[str, object]:
    return {
        "key": candidate.key,
        "route_ranks": dict(candidate.route_ranks),
        "eligible": candidate.eligible,
        "filter_reason": candidate.filter_reason,
        "baseline_rank": candidate.baseline_rank,
        "reranked_rank": candidate.reranked_rank,
        "selected_rank": candidate.selected_rank,
        "signal_ranks": dict(candidate.signal_ranks),
        "salience": _salience_summary(candidate),
    }


def _case_diagnostic(case: RetrievalCaseTrace) -> tuple[dict[str, object], list[dict[str, object]]]:
    by_key = {candidate.key: candidate for candidate in case.candidates}
    candidate_keys = set(by_key)
    eligible_keys = {candidate.key for candidate in case.candidates if candidate.eligible}
    fts_keys = {
        candidate.key for candidate in case.candidates if "fts_literal" in candidate.route_ranks
    }
    baseline = _eligible_order(case.candidates, "baseline_rank")
    reranked = _eligible_order(case.candidates, "reranked_rank")
    routes = sorted({route for item in case.candidates for route in item.route_ranks})
    route_candidates = {
        route: [
            candidate.key
            for candidate in sorted(
                (item for item in case.candidates if route in item.route_ranks),
                key=lambda item: item.route_ranks[route],
            )
        ]
        for route in routes
    }
    errors: list[dict[str, object]] = []

    def add_error(stage: str, keys: set[str]) -> None:
        if not keys:
            return
        errors.append(
            {
                "case_id": case.case_id,
                "stage": stage,
                "keys": sorted(keys),
                "candidate_details": [
                    _candidate_detail(by_key[key]) for key in sorted(keys) if key in by_key
                ],
            }
        )

    stage_order_results = evaluate_stage_order_expectations(
        case.candidates, case.stage_order_expectations
    )
    for expectation in stage_order_results:
        if not expectation["passed"]:
            add_error(
                f"stage_order:{expectation['stage']}",
                {
                    str(expectation["before_key"]),
                    str(expectation["after_key"]),
                },
            )

    add_error("candidate_pool", set(case.expected_keys) - candidate_keys)
    if "fts_route" in case.evaluation_layers:
        add_error("fts_route", set(case.expected_keys) - fts_keys)
    if "policy_filter" in case.evaluation_layers:
        add_error("policy_filter", (set(case.expected_keys) & candidate_keys) - eligible_keys)
    ranked_top = {candidate.key for candidate in reranked[: case.answer_limit]}
    if "ranker" in case.evaluation_layers:
        add_error(
            "ranker",
            (set(case.expected_keys) & eligible_keys) - ranked_top,
        )
    if "final_selection" in case.evaluation_layers:
        add_error(
            "final_selection",
            (set(case.expected_keys) & eligible_keys & ranked_top) - set(case.selected_keys),
        )
    unexpected = set(case.selected_keys) - set(case.expected_keys)
    if unexpected:
        add_error("abstain" if not case.expected_keys else "selection_precision", unexpected)

    near_misses = [
        _candidate_detail(candidate)
        for candidate in case.candidates
        if (
            not case.expected_keys
            and not candidate.eligible
            and candidate.filter_reason != "object_scope_mismatch"
        )
    ]
    diagnostic = {
        "case_id": case.case_id,
        "evaluation_layers": sorted(case.evaluation_layers),
        "expected_keys": sorted(case.expected_keys),
        "route_candidates": route_candidates,
        "candidate_pool": sorted(candidate_keys),
        "eligible_candidates": [candidate.key for candidate in reranked],
        "baseline_ranked": [candidate.key for candidate in baseline],
        "reranked": [candidate.key for candidate in reranked],
        "selected": list(case.selected_keys),
        "stage_order_expectations": stage_order_results,
        "near_misses": near_misses,
        "errors": errors,
    }
    return diagnostic, errors


def _probe_diagnostic(
    probe: ImportanceProbeTrace,
) -> tuple[dict[str, object], list[dict[str, object]], dict[str, object]]:
    by_key = {candidate.key: candidate for candidate in probe.candidates}
    candidate_keys = set(by_key)
    eligible_keys = {candidate.key for candidate in probe.candidates if candidate.eligible}
    baseline = _eligible_order(probe.candidates, "baseline_rank")
    reranked = _eligible_order(probe.candidates, "reranked_rank")
    missing_signal_keys = {
        candidate.key
        for candidate in reranked
        if probe.signal_name not in candidate.signal_ranks
    }
    signal_available = bool(reranked) and not missing_signal_keys
    signal_ranked = (
        sorted(reranked, key=lambda candidate: candidate.signal_ranks[probe.signal_name])
        if signal_available
        else []
    )
    baseline_top = {candidate.key for candidate in baseline[: probe.limit]}
    signal_top = {candidate.key for candidate in signal_ranked[: probe.limit]}
    reranked_top = {candidate.key for candidate in reranked[: probe.limit]}
    selected_top = set(probe.selected_keys[: probe.limit])
    pairwise = [
        (target, comparison)
        for target in sorted(probe.important_keys)
        for comparison in sorted(probe.comparison_keys)
    ]
    candidate_pairs = [
        pair for pair in pairwise if pair[0] in candidate_keys and pair[1] in candidate_keys
    ]
    eligible_pairs = [
        pair for pair in candidate_pairs if pair[0] in eligible_keys and pair[1] in eligible_keys
    ]
    signal_ranked_pairs = eligible_pairs if signal_available else []
    baseline_precedence_hits = sum(
        by_key[target].baseline_rank < by_key[comparison].baseline_rank
        for target, comparison in eligible_pairs
    )
    signal_precedence_hits = sum(
        by_key[target].signal_ranks[probe.signal_name]
        < by_key[comparison].signal_ranks[probe.signal_name]
        for target, comparison in signal_ranked_pairs
    )
    business_precedence_hits = sum(
        by_key[target].reranked_rank < by_key[comparison].reranked_rank
        for target, comparison in eligible_pairs
    )
    pairwise_diagnostic = {
        "requested_pairs": len(pairwise),
        "candidate_pairs": len(candidate_pairs),
        "eligible_pairs": len(eligible_pairs),
        "signal_ranked_pairs": len(signal_ranked_pairs),
        "coverage_status": _pairwise_coverage_status(
            len(pairwise),
            len(candidate_pairs),
            len(eligible_pairs),
            len(signal_ranked_pairs),
        ),
        "baseline_hits": baseline_precedence_hits,
        "signal_hits": signal_precedence_hits,
        "business_hits": business_precedence_hits,
        "baseline_accuracy": _optional_rate(
            baseline_precedence_hits, len(eligible_pairs)
        ),
        "signal_accuracy": _optional_rate(
            signal_precedence_hits, len(signal_ranked_pairs)
        ),
        "business_accuracy": _optional_rate(
            business_precedence_hits, len(eligible_pairs)
        ),
        "signal_pair_coverage": _optional_rate(
            len(signal_ranked_pairs), len(eligible_pairs)
        ),
    }
    errors: list[dict[str, object]] = []

    def add_error(stage: str, keys: set[str]) -> None:
        if keys:
            errors.append(
                {
                    "case_id": probe.probe_id,
                    "stage": stage,
                    "keys": sorted(keys),
                    "candidate_details": [
                        _candidate_detail(by_key[key]) for key in sorted(keys) if key in by_key
                    ],
                }
            )

    add_error("importance_candidate_pool", set(probe.important_keys) - candidate_keys)
    add_error(
        "importance_policy_filter",
        (set(probe.important_keys) & candidate_keys) - eligible_keys,
    )
    if missing_signal_keys:
        add_error("importance_signal_missing", missing_signal_keys)
    elif signal_available:
        add_error(
            "importance_ranker",
            (set(probe.important_keys) & eligible_keys) - signal_top,
        )
    diagnostic = {
        "probe_id": probe.probe_id,
        "limit": probe.limit,
        "signal_name": probe.signal_name,
        "cohort": probe.cohort,
        "important_keys": sorted(probe.important_keys),
        "comparison_keys": sorted(probe.comparison_keys),
        "candidate_salience": {
            candidate.key: _salience_summary(candidate)
            for candidate in sorted(probe.candidates, key=lambda item: item.key)
        },
        "pairwise_precedence": pairwise_diagnostic,
        "candidate_pool": sorted(candidate_keys),
        "eligible_candidates": [candidate.key for candidate in reranked],
        "baseline_ranked": [candidate.key for candidate in baseline],
        "signal_ranked": [candidate.key for candidate in signal_ranked],
        "business_reranked": [candidate.key for candidate in reranked],
        "selected": list(probe.selected_keys),
        "errors": errors,
    }
    return diagnostic, errors, {
        "signal_name": probe.signal_name,
        "cohort": probe.cohort,
        "targets": len(probe.important_keys),
        "candidate_hits": len(set(probe.important_keys) & candidate_keys),
        "eligible_hits": len(set(probe.important_keys) & eligible_keys),
        "baseline_hits": len(set(probe.important_keys) & baseline_top),
        "signal_hits": len(set(probe.important_keys) & signal_top),
        "business_hits": len(set(probe.important_keys) & reranked_top),
        "selected_hits": len(set(probe.important_keys) & selected_top),
        "pairwise_requested_pairs": len(pairwise),
        "pairwise_candidate_pairs": len(candidate_pairs),
        "pairwise_eligible_pairs": len(eligible_pairs),
        "pairwise_signal_ranked_pairs": len(signal_ranked_pairs),
        "pairwise_baseline_hits": baseline_precedence_hits,
        "pairwise_signal_hits": signal_precedence_hits,
        "pairwise_business_hits": business_precedence_hits,
    }


def summarize_retrieval_stages(
    cases: Sequence[RetrievalCaseTrace],
    probes: Sequence[ImportanceProbeTrace],
    prefetch_comparisons: Sequence[PrefetchComparisonTrace] = (),
    vector_rerank: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Aggregate trace-derived metrics while preserving candidate-pool scope.

    ``vector_rerank`` is an optional independently executed diagnostic cohort.
    Keeping it as a named extension preserves the lexical stage metrics while
    making secondary-channel results visible in the same retrieval report.
    """
    case_diagnostics: list[dict[str, object]] = []
    errors: list[dict[str, object]] = []
    for case in cases:
        diagnostic, case_errors = _case_diagnostic(case)
        case_diagnostics.append(diagnostic)
        errors.extend(case_errors)

    candidate_cases = [case for case in cases if "candidate_pool" in case.evaluation_layers]
    answerable = [case for case in candidate_cases if case.expected_keys]
    negative = [case for case in candidate_cases if not case.expected_keys]
    target_total = sum(len(case.expected_keys) for case in answerable)
    candidate_hits = sum(
        len(set(case.expected_keys) & {candidate.key for candidate in case.candidates})
        for case in answerable
    )

    fts_cases = [case for case in cases if "fts_route" in case.evaluation_layers]
    fts_answerable = [case for case in fts_cases if case.expected_keys]
    fts_targets = sum(len(case.expected_keys) for case in fts_answerable)
    fts_hits = sum(
        len(
            set(case.expected_keys)
            & {
                candidate.key
                for candidate in case.candidates
                if "fts_literal" in candidate.route_ranks
            }
        )
        for case in fts_answerable
    )
    fts_negative = [case for case in fts_cases if not case.expected_keys]
    fts_negative_candidates = sum(
        any("fts_literal" in candidate.route_ranks for candidate in case.candidates)
        for case in fts_negative
    )

    policy_cases = [case for case in cases if "policy_filter" in case.evaluation_layers]
    policy_answerable = [case for case in policy_cases if case.expected_keys]
    policy_targets = sum(len(case.expected_keys) for case in policy_answerable)
    policy_hits = sum(
        len(
            set(case.expected_keys)
            & {candidate.key for candidate in case.candidates if candidate.eligible}
        )
        for case in policy_answerable
    )
    policy_negative = [case for case in policy_cases if not case.expected_keys]
    negative_candidates = [candidate for case in policy_negative for candidate in case.candidates]
    negative_eligible = [candidate for candidate in negative_candidates if candidate.eligible]

    ranker_cases = [
        case
        for case in cases
        if "ranker" in case.evaluation_layers and case.expected_keys
    ]
    baseline_ranks: list[int | None] = []
    reranked_ranks: list[int | None] = []
    changed_orders = 0
    for case in ranker_cases:
        baseline = _eligible_order(case.candidates, "baseline_rank")
        reranked = _eligible_order(case.candidates, "reranked_rank")
        baseline_ranks.append(_first_hit_rank(baseline, case.expected_keys))
        reranked_ranks.append(_first_hit_rank(reranked, case.expected_keys))
        if [item.key for item in baseline] != [item.key for item in reranked]:
            changed_orders += 1

    abstain_cases = [case for case in cases if "abstain" in case.evaluation_layers]
    abstain_correct = sum(not case.selected_keys for case in abstain_cases)
    false_answers = len(abstain_cases) - abstain_correct
    false_abstains = sum(not case.selected_keys for case in answerable)
    answerable_covered = len(answerable) - false_abstains
    final_selection_cases = [
        case for case in cases if "final_selection" in case.evaluation_layers
    ]
    final_selection_answerable = [case for case in final_selection_cases if case.expected_keys]
    final_selection_targets = sum(len(case.expected_keys) for case in final_selection_answerable)
    final_selection_hits = sum(
        len(set(case.expected_keys) & set(case.selected_keys))
        for case in final_selection_answerable
    )
    final_selection_false_positive_keys = sum(
        len(set(case.selected_keys) - set(case.expected_keys))
        for case in final_selection_cases
    )

    probe_diagnostics: list[dict[str, object]] = []
    probe_summaries: list[dict[str, object]] = []
    for probe in probes:
        diagnostic, probe_errors, summary = _probe_diagnostic(probe)
        probe_diagnostics.append(diagnostic)
        errors.extend(probe_errors)
        probe_summaries.append(summary)

    def summarize_probe_group(items: Sequence[dict[str, object]]) -> dict[str, object]:
        total_fields = (
            "targets",
            "candidate_hits",
            "eligible_hits",
            "baseline_hits",
            "signal_hits",
            "business_hits",
            "selected_hits",
            "pairwise_requested_pairs",
            "pairwise_candidate_pairs",
            "pairwise_eligible_pairs",
            "pairwise_signal_ranked_pairs",
            "pairwise_baseline_hits",
            "pairwise_signal_hits",
            "pairwise_business_hits",
        )
        totals = {
            field: sum(int(item[field]) for item in items)
            for field in total_fields
        }
        signal_names = {str(item["signal_name"]) for item in items}
        pairwise = {
            "requested_pairs": totals["pairwise_requested_pairs"],
            "candidate_pairs": totals["pairwise_candidate_pairs"],
            "eligible_pairs": totals["pairwise_eligible_pairs"],
            "signal_ranked_pairs": totals["pairwise_signal_ranked_pairs"],
            "coverage_status": _pairwise_coverage_status(
                totals["pairwise_requested_pairs"],
                totals["pairwise_candidate_pairs"],
                totals["pairwise_eligible_pairs"],
                totals["pairwise_signal_ranked_pairs"],
            ),
            "baseline_hits": totals["pairwise_baseline_hits"],
            "signal_hits": totals["pairwise_signal_hits"],
            "business_hits": totals["pairwise_business_hits"],
            "baseline_accuracy": _optional_rate(
                totals["pairwise_baseline_hits"],
                totals["pairwise_eligible_pairs"],
            ),
            "signal_accuracy": _optional_rate(
                totals["pairwise_signal_hits"],
                totals["pairwise_signal_ranked_pairs"],
            ),
            "business_accuracy": _optional_rate(
                totals["pairwise_business_hits"],
                totals["pairwise_eligible_pairs"],
            ),
            "signal_pair_coverage": _optional_rate(
                totals["pairwise_signal_ranked_pairs"],
                totals["pairwise_eligible_pairs"],
            ),
        }
        return {
            **totals,
            "probes": len(items),
            "signal_name": (
                next(iter(signal_names))
                if len(signal_names) == 1
                else "mixed" if signal_names else None
            ),
            "candidate_pool_recall": _rate(
                totals["candidate_hits"], totals["targets"]
            ),
            "eligible_candidate_recall": _rate(
                totals["eligible_hits"], totals["targets"]
            ),
            "baseline_recall_at_limit": _rate(
                totals["baseline_hits"], totals["targets"]
            ),
            "reranked_recall_at_limit": _rate(
                totals["signal_hits"], totals["targets"]
            ),
            "business_recall_at_limit": _rate(
                totals["business_hits"], totals["targets"]
            ),
            "selected_recall_at_limit": _rate(
                totals["selected_hits"], totals["targets"]
            ),
            "rerank_gain_at_limit": round(
                (totals["signal_hits"] - totals["baseline_hits"])
                / max(1, totals["targets"]),
                4,
            ),
            "pairwise_precedence": pairwise,
        }

    importance_by_signal_groups: dict[str, list[dict[str, object]]] = {}
    importance_by_cohort_groups: dict[str, list[dict[str, object]]] = {}
    for item in probe_summaries:
        importance_by_signal_groups.setdefault(str(item["signal_name"]), []).append(item)
        importance_by_cohort_groups.setdefault(str(item["cohort"]), []).append(item)
    importance_summary = summarize_probe_group(probe_summaries)
    importance_by_signal = {
        signal_name: summarize_probe_group(items)
        for signal_name, items in sorted(importance_by_signal_groups.items())
    }
    importance_by_cohort = {
        cohort: summarize_probe_group(items)
        for cohort, items in sorted(importance_by_cohort_groups.items())
    }

    prefetch_diagnostics = [
        {
            "comparison_id": comparison.comparison_id,
            "route": comparison.route,
            "candidate_limit": comparison.candidate_limit,
            "baseline_policy": comparison.baseline_policy,
            "salience_policy": comparison.salience_policy,
            "selected_scope": "full_query",
            "expected_keys": sorted(comparison.expected_keys),
            "baseline_route_candidates": len(comparison.baseline_candidate_keys),
            "salience_route_candidates": len(comparison.salience_candidate_keys),
            "baseline_target_candidates": sorted(
                comparison.expected_keys & comparison.baseline_candidate_keys
            ),
            "salience_target_candidates": sorted(
                comparison.expected_keys & comparison.salience_candidate_keys
            ),
            "baseline_target_route_ranks": {
                key: comparison.baseline_route_ranks[key]
                for key in sorted(comparison.expected_keys & comparison.baseline_route_ranks.keys())
            },
            "salience_target_route_ranks": {
                key: comparison.salience_route_ranks[key]
                for key in sorted(comparison.expected_keys & comparison.salience_route_ranks.keys())
            },
            "baseline_selected_targets": sorted(
                comparison.expected_keys & set(comparison.baseline_selected_keys)
            ),
            "salience_selected_targets": sorted(
                comparison.expected_keys & set(comparison.salience_selected_keys)
            ),
        }
        for comparison in prefetch_comparisons
    ]
    prefetch_target_total = sum(len(item.expected_keys) for item in prefetch_comparisons)
    baseline_prefetch_hits = sum(
        len(item.expected_keys & item.baseline_candidate_keys) for item in prefetch_comparisons
    )
    salience_prefetch_hits = sum(
        len(item.expected_keys & item.salience_candidate_keys) for item in prefetch_comparisons
    )
    baseline_prefetch_selected_hits = sum(
        len(item.expected_keys & set(item.baseline_selected_keys))
        for item in prefetch_comparisons
    )
    salience_prefetch_selected_hits = sum(
        len(item.expected_keys & set(item.salience_selected_keys))
        for item in prefetch_comparisons
    )

    near_misses = [
        {"case_id": case["case_id"], **near_miss}
        for case in case_diagnostics
        for near_miss in case["near_misses"]
    ]
    metrics: dict[str, object] = {
        "candidate_pool": {
            "relevant_hits": candidate_hits,
            "relevant_targets": target_total,
            "relevant_recall": _rate(candidate_hits, target_total),
            "answerable_cases": len(answerable),
            "negative_cases": len(negative),
            "negative_candidate_cases": sum(bool(case.candidates) for case in negative),
        },
        "fts_route": {
            "relevant_hits": fts_hits,
            "relevant_targets": fts_targets,
            "relevant_recall": _rate(fts_hits, fts_targets),
            "negative_cases": len(fts_negative),
            "negative_candidate_cases": fts_negative_candidates,
        },
        "policy_filter": {
            "relevant_hits": policy_hits,
            "relevant_targets": policy_targets,
            "relevant_recall": _rate(policy_hits, policy_targets),
            "negative_candidate_facts": len(negative_candidates),
            "negative_eligible_facts": len(negative_eligible),
            "negative_eligible_rate": _rate(len(negative_eligible), len(negative_candidates)),
        },
        "ranker": {
            "cases": len(ranker_cases),
            "baseline_hit_at_1": _rate(
                sum(rank == 1 for rank in baseline_ranks), len(ranker_cases)
            ),
            "baseline_mrr": round(
                sum(_reciprocal_rank(rank) for rank in baseline_ranks)
                / max(1, len(baseline_ranks)),
                4,
            ),
            "reranked_hit_at_1": _rate(
                sum(rank == 1 for rank in reranked_ranks), len(ranker_cases)
            ),
            "reranked_mrr": round(
                sum(_reciprocal_rank(rank) for rank in reranked_ranks)
                / max(1, len(reranked_ranks)),
                4,
            ),
            "changed_order_cases": changed_orders,
        },
        "final_selection": {
            "answerable_cases": len(final_selection_answerable),
            "relevant_hits": final_selection_hits,
            "relevant_targets": final_selection_targets,
            "relevant_recall": _rate(final_selection_hits, final_selection_targets),
            "false_positive_keys": final_selection_false_positive_keys,
        },
        "abstain": {
            "cases": len(abstain_cases),
            "true_abstains": abstain_correct,
            "false_answers": false_answers,
            "accuracy": _rate(abstain_correct, len(abstain_cases)),
            "false_answer_rate": _rate(false_answers, len(abstain_cases)),
            "answerable_cases": len(answerable),
            "false_abstains": false_abstains,
            "answerable_coverage": _rate(answerable_covered, len(answerable)),
        },
        "importance": {
            **importance_summary,
            "by_signal": importance_by_signal,
            "by_cohort": importance_by_cohort,
            "prefetch_salience_aware": True,
        },
        "prefetch_salience_aware": True,
        "prefetch_sensitivity": {
            "cases": len(prefetch_comparisons),
            "targets": prefetch_target_total,
            "baseline_policy": prefetch_comparisons[0].baseline_policy
            if prefetch_comparisons
            else None,
            "salience_policy": prefetch_comparisons[0].salience_policy
            if prefetch_comparisons
            else None,
            "selected_scope": "full_query" if prefetch_comparisons else None,
            "baseline_candidate_hits": baseline_prefetch_hits,
            "salience_candidate_hits": salience_prefetch_hits,
            "baseline_candidate_recall": _rate(baseline_prefetch_hits, prefetch_target_total),
            "salience_candidate_recall": _rate(salience_prefetch_hits, prefetch_target_total),
            "candidate_recall_delta": round(
                _rate(salience_prefetch_hits, prefetch_target_total)
                - _rate(baseline_prefetch_hits, prefetch_target_total),
                4,
            ),
            "baseline_selected_hits": baseline_prefetch_selected_hits,
            "salience_selected_hits": salience_prefetch_selected_hits,
            "baseline_selected_recall": _rate(
                baseline_prefetch_selected_hits, prefetch_target_total
            ),
            "salience_selected_recall": _rate(
                salience_prefetch_selected_hits, prefetch_target_total
            ),
            "selected_recall_delta": round(
                _rate(salience_prefetch_selected_hits, prefetch_target_total)
                - _rate(baseline_prefetch_selected_hits, prefetch_target_total),
                4,
            ),
            "case_diagnostics": prefetch_diagnostics,
        },
        "case_diagnostics": case_diagnostics,
        "importance_probe_diagnostics": probe_diagnostics,
        "near_misses": near_misses,
        "error_examples": errors[:20],
        "error_example_overflow": max(0, len(errors) - 20),
    }
    if vector_rerank is not None:
        metrics["vector_rerank"] = dict(vector_rerank)
    return metrics
