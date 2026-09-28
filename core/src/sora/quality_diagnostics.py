"""Static quality-diagnostic registry for retrieval and memory trend reports."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal


@dataclass(frozen=True, slots=True)
class QualityDiagnosticSpec:
    """One registered metric path projected into a human-readable diagnostic."""

    id: str
    label: str
    evaluation_id: str
    path: tuple[str, ...]
    group: str
    cohort: bool = False
    cohort_value_path: tuple[str, ...] = ()
    direction: Literal["higher", "lower", "neutral"] = "higher"

    def __post_init__(self) -> None:
        if not self.id.strip() or not self.label.strip():
            raise ValueError("quality diagnostic ids and labels must be non-empty")
        if not self.evaluation_id.strip() or not self.path:
            raise ValueError("quality diagnostics need an evaluation id and path")
        if not self.group.strip():
            raise ValueError("quality diagnostic groups must be non-empty")
        if self.cohort and not self.cohort_value_path:
            raise ValueError("cohort diagnostics need a cohort value path")
        if not self.cohort and self.cohort_value_path:
            raise ValueError("non-cohort diagnostics cannot have a cohort value path")
        if self.direction not in {"higher", "lower", "neutral"}:
            raise ValueError(f"unknown quality diagnostic direction: {self.direction}")


@dataclass(frozen=True, slots=True)
class QualityDiagnosticRegistry:
    """Immutable, allow-listed diagnostic profile."""

    specs: tuple[QualityDiagnosticSpec, ...]

    def __post_init__(self) -> None:
        normalized = tuple(self.specs)
        ids = [spec.id for spec in normalized]
        if len(ids) != len(set(ids)):
            raise ValueError("quality diagnostic ids must be unique")
        object.__setattr__(self, "specs", normalized)

    @classmethod
    def from_specs(cls, specs: Iterable[QualityDiagnosticSpec]) -> QualityDiagnosticRegistry:
        return cls(tuple(specs))

    def register(self, spec: QualityDiagnosticSpec) -> QualityDiagnosticRegistry:
        return type(self)(self.specs + (spec,))

    def select(self, ids: Sequence[str] | None = None) -> tuple[QualityDiagnosticSpec, ...]:
        requested = None if ids is None else tuple(ids)
        if requested is not None and len(requested) != len(set(requested)):
            raise ValueError("quality diagnostic ids must be unique")
        by_id = {spec.id: spec for spec in self.specs}
        if requested is None:
            return self.specs
        unknown = [diagnostic_id for diagnostic_id in requested if diagnostic_id not in by_id]
        if unknown:
            raise ValueError(f"unknown quality diagnostic: {unknown[0]}")
        return tuple(by_id[diagnostic_id] for diagnostic_id in requested)


@dataclass(frozen=True, slots=True)
class RegressionPolicySpec:
    """Gate/advisory policy for one diagnostic regression."""

    diagnostic_id: str
    severity: Literal["gate", "advisory"]

    def __post_init__(self) -> None:
        if not self.diagnostic_id.strip():
            raise ValueError("regression policy diagnostic ids must be non-empty")
        if self.severity not in {"gate", "advisory"}:
            raise ValueError(f"unknown regression severity: {self.severity}")


@dataclass(frozen=True, slots=True)
class RegressionPolicyRegistry:
    """Immutable, allow-listed regression policy profile."""

    policies: tuple[RegressionPolicySpec, ...]

    def __post_init__(self) -> None:
        normalized = tuple(self.policies)
        ids = [policy.diagnostic_id for policy in normalized]
        if len(ids) != len(set(ids)):
            raise ValueError("regression policy diagnostic ids must be unique")
        object.__setattr__(self, "policies", normalized)

    @classmethod
    def from_policies(
        cls,
        policies: Iterable[RegressionPolicySpec],
    ) -> RegressionPolicyRegistry:
        return cls(tuple(policies))

    def register(self, policy: RegressionPolicySpec) -> RegressionPolicyRegistry:
        return type(self)(self.policies + (policy,))

    def severity_for(self, diagnostic_id: str) -> Literal["gate", "advisory"]:
        for policy in self.policies:
            if policy.diagnostic_id == diagnostic_id:
                return policy.severity
        return "advisory"


DEFAULT_QUALITY_DIAGNOSTIC_REGISTRY = QualityDiagnosticRegistry.from_specs(
    (
        QualityDiagnosticSpec(
            "c1.strict_accuracy",
            "C1 strict retrieval accuracy",
            "c1-memory-retrieval-quality",
            ("strict_accuracy",),
            "retrieval",
        ),
        QualityDiagnosticSpec(
            "c1.hit_at_1",
            "C1 retrieval Hit@1",
            "c1-memory-retrieval-quality",
            ("hit_at_1",),
            "retrieval",
        ),
        QualityDiagnosticSpec(
            "c1.recall_at_5",
            "C1 retrieval Recall@5",
            "c1-memory-retrieval-quality",
            ("recall_at_5",),
            "retrieval",
        ),
        QualityDiagnosticSpec(
            "c1.mrr",
            "C1 retrieval MRR",
            "c1-memory-retrieval-quality",
            ("mrr",),
            "retrieval",
        ),
        QualityDiagnosticSpec(
            "c1.abstain_accuracy",
            "C1 abstention accuracy",
            "c1-memory-retrieval-quality",
            ("abstain_accuracy",),
            "retrieval",
        ),
        QualityDiagnosticSpec(
            "c1.importance.recall",
            "C1 importance Recall@K",
            "c1-memory-retrieval-quality",
            ("importance_recall_at_k",),
            "salience",
        ),
        QualityDiagnosticSpec(
            "c1.importance.pairwise_baseline",
            "C1 importance pairwise baseline",
            "c1-memory-retrieval-quality",
            ("importance_pairwise_precedence", "baseline_accuracy"),
            "salience",
        ),
        QualityDiagnosticSpec(
            "c1.importance.pairwise_business",
            "C1 importance pairwise business",
            "c1-memory-retrieval-quality",
            ("importance_pairwise_precedence", "business_accuracy"),
            "salience",
        ),
        QualityDiagnosticSpec(
            "c1.salience.contract_accuracy",
            "C1 salience contract accuracy",
            "c1-memory-retrieval-quality",
            ("salience_contract", "accuracy"),
            "salience",
        ),
        QualityDiagnosticSpec(
            "c1.salience.contract_cases",
            "C1 salience contract cases",
            "c1-memory-retrieval-quality",
            ("salience_contract", "cases"),
            "salience",
            direction="neutral",
        ),
        QualityDiagnosticSpec(
            "c1.retrieval.candidate_recall",
            "C1 candidate pool recall",
            "c1-memory-retrieval-quality",
            ("retrieval_stages", "candidate_pool", "relevant_recall"),
            "retrieval-stages",
        ),
        QualityDiagnosticSpec(
            "c1.retrieval.policy_recall",
            "C1 policy-filter recall",
            "c1-memory-retrieval-quality",
            ("retrieval_stages", "policy_filter", "relevant_recall"),
            "retrieval-stages",
        ),
        QualityDiagnosticSpec(
            "c1.retrieval.final_recall",
            "C1 final selection recall",
            "c1-memory-retrieval-quality",
            ("retrieval_stages", "final_selection", "relevant_recall"),
            "retrieval-stages",
        ),
        QualityDiagnosticSpec(
            "c1.retrieval.reranked_mrr",
            "C1 reranked MRR",
            "c1-memory-retrieval-quality",
            ("retrieval_stages", "ranker", "reranked_mrr"),
            "retrieval-stages",
        ),
        QualityDiagnosticSpec(
            "c1.vector_rerank.accuracy",
            "C1 bounded vector rerank accuracy",
            "c1-memory-retrieval-quality",
            ("retrieval_stages", "vector_rerank", "accuracy"),
            "vector",
        ),
        QualityDiagnosticSpec(
            "c1.context.default_recall",
            "C1 default context retention",
            "c1-memory-retrieval-quality",
            ("retrieval_stages", "context_budget", "profiles", "default", "context_recall"),
            "context-budget",
        ),
        QualityDiagnosticSpec(
            "c1.context.stress_recall",
            "C1 stress context retention",
            "c1-memory-retrieval-quality",
            ("retrieval_stages", "context_budget", "profiles", "stress", "context_recall"),
            "context-budget",
        ),
        QualityDiagnosticSpec(
            "c1.context.stress_abstain_safety",
            "C1 stress context abstention safety",
            "c1-memory-retrieval-quality",
            (
                "retrieval_stages",
                "context_budget",
                "profiles",
                "stress",
                "abstain_safety",
            ),
            "context-budget",
        ),
        QualityDiagnosticSpec(
            "c1.context.stress_importance_recall",
            "C1 stress context importance retention",
            "c1-memory-retrieval-quality",
            (
                "retrieval_stages",
                "context_budget",
                "profiles",
                "stress",
                "importance_target_recall",
            ),
            "context-budget",
        ),
        QualityDiagnosticSpec(
            "c1.context.required_policy_retention",
            "C1 required context policy retention",
            "c1-memory-retrieval-quality",
            (
                "retrieval_stages",
                "context_budget",
                "profiles",
                "stress",
                "required_policy_retention",
            ),
            "context-budget",
        ),
        QualityDiagnosticSpec(
            "c1.context.runtime.default_recall",
            "C1 runtime default context retention",
            "c1-memory-retrieval-quality",
            (
                "retrieval_stages",
                "runtime_context_budget",
                "profiles",
                "default",
                "context_recall",
            ),
            "context-budget-runtime",
        ),
        QualityDiagnosticSpec(
            "c1.context.runtime.stress_recall",
            "C1 runtime stress context retention",
            "c1-memory-retrieval-quality",
            (
                "retrieval_stages",
                "runtime_context_budget",
                "profiles",
                "stress",
                "context_recall",
            ),
            "context-budget-runtime",
        ),
        QualityDiagnosticSpec(
            "c1.context.runtime.stress_abstain_safety",
            "C1 runtime stress context abstention safety",
            "c1-memory-retrieval-quality",
            (
                "retrieval_stages",
                "runtime_context_budget",
                "profiles",
                "stress",
                "abstain_safety",
            ),
            "context-budget-runtime",
        ),
        QualityDiagnosticSpec(
            "c1.context.runtime.stress_importance_recall",
            "C1 runtime stress importance retention",
            "c1-memory-retrieval-quality",
            (
                "retrieval_stages",
                "runtime_context_budget",
                "profiles",
                "stress",
                "importance_target_recall",
            ),
            "context-budget-runtime",
        ),
        QualityDiagnosticSpec(
            "c1.context.runtime.required_policy_retention",
            "C1 runtime required context policy retention",
            "c1-memory-retrieval-quality",
            (
                "retrieval_stages",
                "runtime_context_budget",
                "profiles",
                "stress",
                "required_policy_retention",
            ),
            "context-budget-runtime",
        ),
        QualityDiagnosticSpec(
            "c1.runtime_lifecycle.accuracy",
            "C1 real runtime memory lifecycle accuracy",
            "c1-runtime-memory-lifecycle",
            ("accuracy",),
            "runtime-memory-lifecycle",
        ),
        QualityDiagnosticSpec(
            "c1.runtime_lifecycle.correction",
            "C1 runtime correction next-turn accuracy",
            "c1-runtime-memory-lifecycle",
            ("by_scenario", "correction_next_turn", "accuracy"),
            "runtime-memory-lifecycle",
        ),
        QualityDiagnosticSpec(
            "c1.runtime_lifecycle.forget",
            "C1 runtime forget invalidation accuracy",
            "c1-runtime-memory-lifecycle",
            ("by_scenario", "forget_context_and_retrieval", "accuracy"),
            "runtime-memory-lifecycle",
        ),
        QualityDiagnosticSpec(
            "c1.runtime_lifecycle.late_evidence",
            "C1 runtime late-evidence ordering accuracy",
            "c1-runtime-memory-lifecycle",
            ("by_scenario", "late_evidence", "accuracy"),
            "runtime-memory-lifecycle",
        ),
        QualityDiagnosticSpec(
            "c1.runtime_lifecycle.critical_boundary",
            "C1 runtime critical-boundary budget accuracy",
            "c1-runtime-memory-lifecycle",
            ("by_scenario", "critical_boundary_budget", "accuracy"),
            "runtime-memory-lifecycle",
        ),
        QualityDiagnosticSpec(
            "c1.runtime_lifecycle.relationship_agreement",
            "C1 current relationship-agreement prompt accuracy",
            "c1-runtime-memory-lifecycle",
            ("by_scenario", "relationship_agreement_revision", "accuracy"),
            "runtime-memory-lifecycle",
        ),
        QualityDiagnosticSpec(
            "c1.importance.pairwise.business_by_cohort",
            "C1 importance pairwise business by cohort",
            "c1-memory-retrieval-quality",
            ("importance_pairwise_precedence", "by_cohort"),
            "salience",
            cohort=True,
            cohort_value_path=("business_accuracy",),
        ),
        QualityDiagnosticSpec(
            "c1.importance.pairwise.baseline_by_cohort",
            "C1 importance pairwise baseline by cohort",
            "c1-memory-retrieval-quality",
            ("importance_pairwise_precedence", "by_cohort"),
            "salience",
            cohort=True,
            cohort_value_path=("baseline_accuracy",),
        ),
        QualityDiagnosticSpec(
            "c1.importance.recall_by_cohort",
            "C1 importance recall by cohort",
            "c1-memory-retrieval-quality",
            ("retrieval_stages", "importance", "by_cohort"),
            "salience",
            cohort=True,
            cohort_value_path=("business_recall_at_limit",),
        ),
        QualityDiagnosticSpec(
            "open.final_recall_at_5",
            "Open retrieval final Recall@5",
            "c1-open-memory-retrieval-quality",
            ("final_recall_at_5",),
            "open-retrieval",
        ),
        QualityDiagnosticSpec(
            "open.false_answer_rate",
            "Open retrieval false-answer rate",
            "c1-open-memory-retrieval-quality",
            ("false_answer_rate",),
            "open-retrieval",
            direction="lower",
        ),
        QualityDiagnosticSpec(
            "open.temporal_consistency",
            "Open retrieval temporal consistency",
            "c1-open-memory-retrieval-quality",
            ("temporal_consistency",),
            "open-retrieval",
        ),
        QualityDiagnosticSpec(
            "open.importance_business_accuracy",
            "Open retrieval importance business precedence",
            "c1-open-memory-retrieval-quality",
            ("importance_pairwise", "business_accuracy"),
            "open-retrieval",
        ),
        QualityDiagnosticSpec(
            "open.importance_eligible_pair_coverage",
            "Open retrieval importance eligible-pair coverage",
            "c1-open-memory-retrieval-quality",
            ("importance_pairwise", "eligible_pair_coverage"),
            "open-retrieval",
        ),
        QualityDiagnosticSpec(
            "open.trace_completeness",
            "Open retrieval trace completeness",
            "c1-open-memory-retrieval-quality",
            ("trace_completeness",),
            "open-retrieval",
        ),
        QualityDiagnosticSpec(
            "persona.shape_accuracy",
            "Persona dialogue shape accuracy",
            "m1-persona-dialogue-contract",
            ("shape_accuracy",),
            "persona_dialogue",
        ),
        QualityDiagnosticSpec(
            "persona.boilerplate_rate",
            "Persona dialogue AI-boilerplate rate",
            "m1-persona-dialogue-contract",
            ("boilerplate_rate",),
            "persona_dialogue",
            direction="lower",
        ),
        QualityDiagnosticSpec(
            "persona.truth_boundary_accuracy",
            "Persona dialogue honesty/uncertainty boundary accuracy",
            "m1-persona-dialogue-contract",
            ("truth_boundary_accuracy",),
            "persona_dialogue",
        ),
        QualityDiagnosticSpec(
            "persona.coverage_accuracy",
            "Persona dialogue multi-topic coverage accuracy",
            "m1-persona-dialogue-contract",
            ("coverage_accuracy",),
            "persona_dialogue",
        ),
        QualityDiagnosticSpec(
            "persona.manual_review_required",
            "Persona dialogue checks needing human review",
            "m1-persona-dialogue-contract",
            ("manual_review_required",),
            "persona_dialogue",
            direction="neutral",
        ),
    )
)

DEFAULT_REGRESSION_POLICY_REGISTRY = RegressionPolicyRegistry.from_policies(
    (
        RegressionPolicySpec("c1.strict_accuracy", "gate"),
        RegressionPolicySpec("c1.abstain_accuracy", "gate"),
        RegressionPolicySpec("c1.salience.contract_accuracy", "gate"),
        RegressionPolicySpec("c1.retrieval.candidate_recall", "gate"),
        RegressionPolicySpec("c1.retrieval.policy_recall", "gate"),
        RegressionPolicySpec("c1.retrieval.final_recall", "gate"),
        RegressionPolicySpec("c1.vector_rerank.accuracy", "gate"),
        RegressionPolicySpec("c1.context.required_policy_retention", "gate"),
        RegressionPolicySpec("c1.context.runtime.required_policy_retention", "gate"),
        RegressionPolicySpec("c1.runtime_lifecycle.accuracy", "gate"),
        RegressionPolicySpec("c1.runtime_lifecycle.forget", "gate"),
        RegressionPolicySpec("c1.runtime_lifecycle.late_evidence", "gate"),
        RegressionPolicySpec("c1.runtime_lifecycle.critical_boundary", "gate"),
        RegressionPolicySpec("c1.runtime_lifecycle.relationship_agreement", "gate"),
        RegressionPolicySpec("open.false_answer_rate", "gate"),
        RegressionPolicySpec("open.temporal_consistency", "gate"),
        RegressionPolicySpec("open.trace_completeness", "gate"),
    )
)


def project_quality_diagnostics(
    profile: Mapping[str, Any],
    *,
    registry: QualityDiagnosticRegistry = DEFAULT_QUALITY_DIAGNOSTIC_REGISTRY,
) -> dict[str, Any]:
    """Project registered paths into stable diagnostics with missing states."""

    quality = profile.get("quality", profile)
    if not isinstance(quality, Mapping):
        raise ValueError("quality profile must be an object")
    metric_artifacts = quality.get("metrics")
    if not isinstance(metric_artifacts, Mapping):
        raise ValueError("quality profile must contain metrics")

    diagnostics: list[dict[str, Any]] = []
    for spec in registry.specs:
        artifact = metric_artifacts.get(spec.evaluation_id)
        metrics = artifact.get("metrics") if isinstance(artifact, Mapping) else None
        value: Any = metrics
        missing_at: str | None = None
        for part in spec.path:
            if not isinstance(value, Mapping) or part not in value:
                missing_at = part
                value = None
                break
            value = value[part]
        if spec.cohort and missing_at is None:
            cohort_values: dict[str, Any] = {}
            if isinstance(value, Mapping):
                for cohort, cohort_metric in value.items():
                    cohort_value = cohort_metric
                    cohort_missing = False
                    for part in spec.cohort_value_path:
                        if not isinstance(cohort_value, Mapping) or part not in cohort_value:
                            cohort_missing = True
                            cohort_value = None
                            break
                        cohort_value = cohort_value[part]
                    cohort_values[str(cohort)] = None if cohort_missing else cohort_value
                value = cohort_values
            else:
                missing_at = "cohort"
                value = None
        diagnostics.append(
            {
                "id": spec.id,
                "label": spec.label,
                "group": spec.group,
                "evaluation_id": spec.evaluation_id,
                "path": list(spec.path),
                "status": "ok" if missing_at is None else "missing",
                "missing_at": missing_at,
                "value": value,
                "cohorts": value if spec.cohort and missing_at is None else None,
            }
        )

    by_group: dict[str, list[dict[str, Any]]] = {}
    for diagnostic in diagnostics:
        by_group.setdefault(str(diagnostic["group"]), []).append(diagnostic)
    return {
        "registry_size": len(registry.specs),
        "diagnostics": diagnostics,
        "by_group": by_group,
        "missing": [item["id"] for item in diagnostics if item["status"] == "missing"],
        "failure_samples": _collect_failure_samples(profile),
    }


def _collect_failure_samples(profile: Mapping[str, Any]) -> dict[str, Any]:
    """Collect compact, allow-listed failure evidence without raw fixture text."""

    quality = profile.get("quality", profile)
    metric_artifacts = quality.get("metrics") if isinstance(quality, Mapping) else None
    if not isinstance(metric_artifacts, Mapping):
        return {"count": 0, "samples": []}

    samples: list[dict[str, Any]] = []

    def add_case_ids(
        evaluation_id: str,
        source: str,
        case_ids: Any,
    ) -> None:
        if not isinstance(case_ids, Sequence) or isinstance(case_ids, (str, bytes)):
            return
        for case_id in case_ids:
            if isinstance(case_id, str) and case_id.strip():
                samples.append(
                    {
                        "evaluation_id": evaluation_id,
                        "source": source,
                        "case_id": case_id,
                        "reason": "failed_case",
                    }
                )

    for evaluation_id, artifact in metric_artifacts.items():
        if not isinstance(artifact, Mapping):
            continue
        metrics = artifact.get("metrics")
        if not isinstance(metrics, Mapping):
            continue
        for path in (
            ("failed_case_ids",),
            ("salience_contract", "failed_case_ids"),
            ("salience_scale", "failed_case_ids"),
            ("retrieval_stages", "vector_rerank", "failed_case_ids"),
            (
                "retrieval_stages",
                "context_budget",
                "profiles",
                "stress",
                "failed_case_ids",
            ),
            (
                "retrieval_stages",
                "runtime_context_budget",
                "profiles",
                "stress",
                "failed_case_ids",
            ),
            (
                "retrieval_stages",
                "runtime_context_budget",
                "profiles",
                "stress",
                "failed_probe_ids",
            ),
        ):
            value: Any = metrics
            for part in path:
                value = value.get(part) if isinstance(value, Mapping) else None
            add_case_ids(str(evaluation_id), ".".join(path), value)

        retrieval_stages = metrics.get("retrieval_stages")
        if isinstance(retrieval_stages, Mapping):
            error_examples = retrieval_stages.get("error_examples")
            if isinstance(error_examples, Sequence) and not isinstance(
                error_examples, (str, bytes)
            ):
                for example in error_examples:
                    if isinstance(example, Mapping):
                        samples.append(
                            {
                                "evaluation_id": str(evaluation_id),
                                "source": "retrieval_stages.error_examples",
                                "case_id": example.get("case_id"),
                                "stage": example.get("stage"),
                                "route": example.get("route"),
                                "reason": "stage_error",
                            }
                        )
            case_diagnostics = retrieval_stages.get("case_diagnostics")
            if isinstance(case_diagnostics, Sequence) and not isinstance(
                case_diagnostics, (str, bytes)
            ):
                for case in case_diagnostics:
                    if not isinstance(case, Mapping) or not case.get("errors"):
                        continue
                    samples.append(
                        {
                            "evaluation_id": str(evaluation_id),
                            "source": "retrieval_stages.case_diagnostics",
                            "case_id": case.get("case_id"),
                            "reason": "case_error",
                            "error_count": len(case["errors"])
                            if isinstance(case["errors"], Sequence)
                            else None,
                        }
                    )

        open_case_diagnostics = metrics.get("case_diagnostics")
        if isinstance(open_case_diagnostics, Sequence) and not isinstance(
            open_case_diagnostics, (str, bytes)
        ):
            for case in open_case_diagnostics:
                if not isinstance(case, Mapping) or case.get("passed") is not False:
                    continue
                failed_stages = case.get("failed_stages")
                samples.append(
                    {
                        "evaluation_id": str(evaluation_id),
                        "source": "case_diagnostics",
                        "case_id": case.get("id"),
                        "stage": (
                            failed_stages[0]
                            if isinstance(failed_stages, Sequence)
                            and not isinstance(failed_stages, (str, bytes))
                            and failed_stages
                            else None
                        ),
                        "reason": "open_retrieval_stage_error",
                    }
                )

    evaluations = quality.get("evaluations") if isinstance(quality, Mapping) else None
    if isinstance(evaluations, Sequence) and not isinstance(evaluations, (str, bytes)):
        for evaluation in evaluations:
            if not isinstance(evaluation, Mapping):
                continue
            for case in evaluation.get("cases", ()):
                if isinstance(case, Mapping) and case.get("status") == "FAIL":
                    samples.append(
                        {
                            "evaluation_id": evaluation.get("id"),
                            "source": "evaluation.cases",
                            "case_id": case.get("id"),
                            "reason": "case_failed",
                        }
                    )

    deduplicated: dict[tuple[Any, ...], dict[str, Any]] = {}
    for sample in samples:
        key = (
            sample.get("evaluation_id"),
            sample.get("source"),
            sample.get("case_id"),
            sample.get("reason"),
        )
        deduplicated[key] = sample
    values = list(deduplicated.values())
    return {"count": len(values), "samples": values}


def build_offline_trend(
    profiles: Sequence[Mapping[str, Any]],
    *,
    labels: Sequence[str] | None = None,
    registry: QualityDiagnosticRegistry = DEFAULT_QUALITY_DIAGNOSTIC_REGISTRY,
    regression_policy: RegressionPolicyRegistry = DEFAULT_REGRESSION_POLICY_REGISTRY,
) -> dict[str, Any]:
    """Build a stable series artifact for local quality/performance comparison."""

    if not profiles:
        raise ValueError("offline trend needs at least one profile")
    if labels is not None and len(labels) != len(profiles):
        raise ValueError("trend labels must match profile count")
    series: list[dict[str, Any]] = []
    for index, profile in enumerate(profiles):
        diagnostics = project_quality_diagnostics(profile, registry=registry)
        quality = profile.get("quality")
        performance = profile.get("performance")
        if not isinstance(quality, Mapping) or not isinstance(performance, Mapping):
            raise ValueError("offline trend profiles must contain quality/performance")
        suite = performance.get("suite")
        series.append(
            {
                "label": labels[index] if labels is not None else f"profile-{index + 1}",
                "generated_at": quality.get("generated_at"),
                "quality_summary": quality.get("summary"),
                "performance_summary": (
                    suite.get("summary") if isinstance(suite, Mapping) else None
                ),
                "diagnostics": {
                    item["id"]: {
                        "status": item["status"],
                        "value": item["value"],
                        "group": item["group"],
                    }
                    for item in diagnostics["diagnostics"]
                },
                "failure_samples": diagnostics["failure_samples"],
            }
        )
    comparisons: list[dict[str, Any]] = []
    for previous, current in zip(series, series[1:], strict=False):
        changes: list[dict[str, Any]] = []
        regressions: list[dict[str, Any]] = []
        for spec in registry.specs:
            before = previous["diagnostics"][spec.id]
            after = current["diagnostics"][spec.id]
            change = _compare_diagnostic_values(
                spec,
                before,
                after,
                regression_policy=regression_policy,
                previous_label=str(previous["label"]),
                current_label=str(current["label"]),
            )
            changes.append(change)
            if change["regression"]:
                regressions.append(change)
        comparisons.append(
            {
                "from": previous["label"],
                "to": current["label"],
                "changes": changes,
                "regressions": regressions,
                "regression_count": len(regressions),
                "failure_sample_delta": _failure_sample_delta(previous, current),
            }
        )
    return {
        "schema_version": 1,
        "report_type": "offline-trend",
        "diagnostic_registry_size": len(registry.specs),
        "diagnostic_ids": [spec.id for spec in registry.specs],
        "series": series,
        "comparisons": comparisons,
        "gate_failures": [
            change
            for comparison in comparisons
            for change in comparison["regressions"]
            if change["severity"] == "gate"
        ],
        "advisory_regressions": [
            change
            for comparison in comparisons
            for change in comparison["regressions"]
            if change["severity"] == "advisory"
        ],
    }


def _compare_diagnostic_values(
    spec: QualityDiagnosticSpec,
    before: Mapping[str, Any],
    after: Mapping[str, Any],
    *,
    regression_policy: RegressionPolicyRegistry,
    previous_label: str,
    current_label: str,
) -> dict[str, Any]:
    before_value = before.get("value")
    after_value = after.get("value")
    if isinstance(before_value, Mapping) or isinstance(after_value, Mapping):
        before_map = before_value if isinstance(before_value, Mapping) else {}
        after_map = after_value if isinstance(after_value, Mapping) else {}
        cohorts = sorted(set(before_map) | set(after_map))
        cohort_deltas = {
            cohort: _numeric_delta(before_map.get(cohort), after_map.get(cohort))
            for cohort in cohorts
        }
        regression = spec.direction != "neutral" and any(
            _is_regression(spec.direction, delta) for delta in cohort_deltas.values()
        )
        severity = regression_policy.severity_for(spec.id)
        return {
            "id": spec.id,
            "from": previous_label,
            "to": current_label,
            "direction": spec.direction,
            "delta": cohort_deltas,
            "regression": regression,
            "severity": severity,
            "comparable": bool(cohort_deltas) and all(
                delta is not None for delta in cohort_deltas.values()
            ),
        }
    delta = _numeric_delta(before_value, after_value)
    severity = regression_policy.severity_for(spec.id)
    return {
        "id": spec.id,
        "from": previous_label,
        "to": current_label,
        "direction": spec.direction,
        "delta": delta,
        "regression": bool(delta is not None and _is_regression(spec.direction, delta)),
        "severity": severity,
        "comparable": delta is not None,
    }


def _failure_sample_delta(
    previous: Mapping[str, Any],
    current: Mapping[str, Any],
) -> dict[str, Any]:
    def keys(series: Mapping[str, Any]) -> set[tuple[Any, ...]]:
        samples = series.get("failure_samples", {}).get("samples", [])
        if not isinstance(samples, Sequence) or isinstance(samples, (str, bytes)):
            return set()
        return {
            (
                item.get("evaluation_id"),
                item.get("source"),
                item.get("case_id"),
                item.get("reason"),
            )
            for item in samples
            if isinstance(item, Mapping)
        }

    before = keys(previous)
    after = keys(current)
    return {
        "before_count": len(before),
        "after_count": len(after),
        "new": [list(item) for item in sorted(after - before, key=str)],
        "resolved": [list(item) for item in sorted(before - after, key=str)],
        "count_delta": len(after) - len(before),
    }


def _numeric_delta(before: Any, after: Any) -> float | None:
    if isinstance(before, bool) or isinstance(after, bool):
        return None
    if not isinstance(before, (int, float)) or not isinstance(after, (int, float)):
        return None
    return float(after) - float(before)


def _is_regression(direction: str, delta: float | None) -> bool:
    if delta is None or direction == "neutral":
        return False
    return delta < 0 if direction == "higher" else delta > 0
