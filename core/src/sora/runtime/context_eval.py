"""Deterministic context-budget diagnostics for retrieval quality reports."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sora.runtime.context import (
    DEFAULT_CONTEXT_BUDGET_PROFILE_REGISTRY,
    ContextBudgetProfile,
    ContextItem,
)


@dataclass(frozen=True, slots=True)
class ContextBudgetEvalProfile:
    """One bounded context profile used only by the offline evaluator."""

    id: str
    max_tokens: int
    noise_items: int
    noise_token_cost: int = 18
    builder_profile: ContextBudgetProfile | None = None

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("context evaluation profile ids must be non-empty")
        if self.max_tokens <= 0 or self.noise_items < 0 or self.noise_token_cost <= 0:
            raise ValueError("context evaluation profile bounds must be positive")
        if self.builder_profile is None:
            object.__setattr__(
                self,
                "builder_profile",
                ContextBudgetProfile(self.id, self.max_tokens),
            )
        elif (
            self.builder_profile.id != self.id
            or self.builder_profile.max_tokens != self.max_tokens
        ):
            raise ValueError("context evaluation profile and builder profile must match")


DEFAULT_CONTEXT_BUDGET_EVAL_PROFILES = (
    ContextBudgetEvalProfile(
        "default",
        4096,
        0,
        builder_profile=DEFAULT_CONTEXT_BUDGET_PROFILE_REGISTRY.get("default"),
    ),
    ContextBudgetEvalProfile(
        "stress",
        128,
        18,
        builder_profile=DEFAULT_CONTEXT_BUDGET_PROFILE_REGISTRY.get("stress"),
    ),
)

# A stored confidence in [0, 1] becomes a 0-10 contribution to the fact's priority.
# Named so the scale reads as a design choice rather than a magic 10 next to a 70.
CONFIDENCE_DECILE_SCALE = 10


def _importance_level(value: Any) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return {
        "routine": 0,
        "episodic": 0,
        "deemphasized": 0,
        "high": 1,
        "critical": 2,
    }.get(str(value), 0)


def _fact_priority(fact: Mapping[str, Any]) -> int:
    confidence = fact.get("confidence")
    confidence_score = (
        int(float(confidence) * CONFIDENCE_DECILE_SCALE)
        if isinstance(confidence, (int, float))
        else 0
    )
    return 70 + _importance_level(fact.get("importance_tier")) * 20 + confidence_score


def _fact_item(key: str, fact: Mapping[str, Any]) -> ContextItem:
    return ContextItem(
        item_id=f"assertion:{key}",
        kind="memory_fact",
        content=f"memory assertion {key}",
        source_ref=f"assertion:{key}",
        confidence=(
            float(fact["confidence"])
            if isinstance(fact.get("confidence"), (int, float))
            else None
        ),
        section="memory",
        instruction_class="memory_fact",
        priority=_fact_priority(fact),
    )


def summarize_context_trace(
    trace: Mapping[str, Any],
    *,
    expected_ids: Sequence[str] = (),
    important_ids: Sequence[str] = (),
    required_ids: Sequence[str] = (),
    baseline_ids: Sequence[str] = (),
) -> dict[str, Any]:
    """Project a runtime context trace into compact, content-free metrics.

    ``baseline_ids`` are frozen-baseline assertion ids (explicit CRITICAL
    boundaries, design: memory-frozen-baseline-20261010): presence-guaranteed
    every turn, never retrieved. An abstain case with no expected facts may
    still carry them without failing the no-assertion check -- the invariant
    is that *retrieval* must not leak into an abstaining turn, not that
    long-held boundaries vanish from the prompt.
    """

    included = {
        str(item_id)
        for item_id in trace.get("included_ids", ())
        if isinstance(item_id, str)
    }
    dropped = [
        str(item_id)
        for item_id in trace.get("dropped_ids", ())
        if isinstance(item_id, str)
    ]
    expected = {str(item_id) for item_id in expected_ids}
    important = {str(item_id) for item_id in important_ids}
    required = {str(item_id) for item_id in required_ids}
    baseline = {str(item_id) for item_id in baseline_ids}
    relevant = len(included & expected)
    target_hits = len(included & important)
    required_retained = required <= included
    context_recall = relevant / len(expected) if expected else 1.0
    target_recall = target_hits / len(important) if important else 1.0
    assertion_ids = {item_id for item_id in included if item_id.startswith("assertion:")}
    passed = context_recall == 1.0 and target_recall == 1.0 and (
        bool(expected) or bool(important) or not (assertion_ids - baseline)
    )
    item_costs = {
        str(item["id"]): int(item["token_cost"])
        for item in trace.get("items", ())
        if isinstance(item, Mapping)
        and isinstance(item.get("id"), str)
        and type(item.get("token_cost")) is int
    }
    return {
        "profile_id": trace.get("profile_id"),
        "passed": passed,
        "context_recall": round(context_recall, 4),
        "expected_count": len(expected),
        "retained_count": len(included & expected),
        "retained_ids": sorted(included & expected),
        "target_recall": round(target_recall, 4),
        "target_count": len(important),
        "required_retention": 1.0 if required_retained else 0.0,
        "required_ids": sorted(required),
        "included_ids": sorted(included),
        "dropped_ids": dropped,
        "budget_status": trace.get("budget_status"),
        "budget_tokens": trace.get("budget_tokens"),
        "estimated_tokens": trace.get("estimated_tokens"),
        "section_usage": trace.get("section_usage"),
        "item_costs": item_costs,
    }


def evaluate_runtime_context_budget(
    *,
    traces_by_profile: Mapping[str, Mapping[str, Mapping[str, Any]]],
    cases: Sequence[Mapping[str, Any]],
    importance_probes: Sequence[Mapping[str, Any]],
    fact_ids: Mapping[str, str],
    required_policy_by_case: Mapping[str, Sequence[str]] | None = None,
    baseline_fact_keys: Sequence[str] = (),
) -> dict[str, Any]:
    """Evaluate content-free traces emitted by the real runtime assembly path.

    ``baseline_fact_keys`` names the dataset facts whose assertions form the
    frozen baseline; their assertion ids are exempted from the abstain
    no-assertion check (see :func:`summarize_context_trace`).
    """

    normalized_cases = tuple(cases)
    normalized_probes = tuple(importance_probes)
    policy_by_case = required_policy_by_case or {}
    baseline_ids = tuple(
        f"assertion:{fact_ids[key]}"
        for key in baseline_fact_keys
        if key in fact_ids
    )
    profile_results: dict[str, dict[str, Any]] = {}
    for profile_id, traces in traces_by_profile.items():
        case_results: list[dict[str, Any]] = []
        for case in normalized_cases:
            case_id = str(case["id"])
            trace = traces.get(case_id)
            expected_ids = tuple(
                f"assertion:{fact_ids[key]}"
                for key in case.get("expected_keys", ())
                if key in fact_ids
            )
            summary = summarize_context_trace(
                trace or {},
                expected_ids=expected_ids,
                required_ids=policy_by_case.get(case_id, ()),
                baseline_ids=baseline_ids,
            )
            if trace is None:
                summary["passed"] = False
                summary["trace_missing"] = True
            else:
                summary["trace_missing"] = False
                summary["profile_mismatch"] = (
                    trace.get("profile_id") not in {None, str(profile_id)}
                )
                if summary["profile_mismatch"]:
                    summary["passed"] = False
            summary["case_id"] = case_id
            case_results.append(summary)

        probe_results: list[dict[str, Any]] = []
        for probe in normalized_probes:
            probe_id = str(probe["id"])
            trace = traces.get(probe_id)
            important_ids = tuple(
                f"assertion:{fact_ids[key]}"
                for key in probe.get("important_keys", ())
                if key in fact_ids
            )
            summary = summarize_context_trace(
                trace or {},
                important_ids=important_ids,
            )
            if trace is None:
                summary["passed"] = False
                summary["trace_missing"] = True
            else:
                summary["trace_missing"] = False
                summary["profile_mismatch"] = (
                    trace.get("profile_id") not in {None, str(profile_id)}
                )
                if summary["profile_mismatch"]:
                    summary["passed"] = False
            summary["probe_id"] = probe_id
            probe_results.append(summary)

        all_results = [*case_results, *probe_results]
        policy_retention = all(
            bool(item["required_retention"]) for item in case_results
        )
        abstain_cases = [
            item for item in case_results if int(item["expected_count"]) == 0
        ]
        profile_results[str(profile_id)] = {
            "cases": len(case_results),
            "passed": sum(bool(item["passed"]) for item in case_results),
            "failed": sum(not bool(item["passed"]) for item in case_results),
            "accuracy": round(
                sum(bool(item["passed"]) for item in case_results)
                / max(1, len(case_results)),
                4,
            ),
            "context_recall": round(
                sum(float(item["context_recall"]) for item in case_results)
                / max(1, len(case_results)),
                4,
            ),
            "abstain_safety": round(
                sum(bool(item["passed"]) for item in abstain_cases)
                / max(1, len(abstain_cases)),
                4,
            ),
            "importance_cases": len(probe_results),
            "importance_target_recall": round(
                sum(float(item["target_recall"]) for item in probe_results)
                / max(1, len(probe_results)),
                4,
            ),
            "required_policy_retention": 1.0 if policy_retention else 0.0,
            "dropped_items": sum(
                len(item.get("dropped_ids", ())) for item in all_results
            ),
            "case_ids": [str(item["case_id"]) for item in case_results],
            "failed_case_ids": [
                str(item["case_id"])
                for item in case_results
                if not item["passed"]
            ],
            "probe_ids": [str(item["probe_id"]) for item in probe_results],
            "failed_probe_ids": [
                str(item["probe_id"])
                for item in probe_results
                if not item["passed"]
            ],
            "trace_missing": any(bool(item["trace_missing"]) for item in all_results),
            "case_diagnostics": case_results,
            "probe_diagnostics": probe_results,
        }

    return {
        "profiles": profile_results,
        "profile_ids": [str(profile_id) for profile_id in traces_by_profile],
        "metric_mode": "context_selection_runtime_trace_v1",
    }


def evaluate_context_budget(
    *,
    cases: Sequence[Mapping[str, Any]],
    importance_probes: Sequence[Mapping[str, Any]],
    fact_metadata: Mapping[str, Mapping[str, Any]],
    profiles: Sequence[ContextBudgetEvalProfile] = DEFAULT_CONTEXT_BUDGET_EVAL_PROFILES,
) -> dict[str, Any]:
    """Measure context retention without copying fixture or memory text."""

    normalized_cases = tuple(cases)
    normalized_probes = tuple(importance_probes)
    normalized_profiles = tuple(profiles)
    profile_ids = [profile.id for profile in normalized_profiles]
    if len(profile_ids) != len(set(profile_ids)):
        raise ValueError("context evaluation profile ids must be unique")

    profile_results: dict[str, dict[str, Any]] = {}
    for profile in normalized_profiles:
        builder = profile.builder_profile.build()
        case_results: list[dict[str, Any]] = []
        for case in normalized_cases:
            expected = tuple(str(key) for key in case.get("expected_keys", ()))
            selected = tuple(str(key) for key in case.get("selected_keys", ()))
            items: list[ContextItem] = [
                ContextItem(
                    item_id="response.policy",
                    kind="response_policy",
                    content="response policy",
                    section="system",
                    instruction_class="system_rule",
                    priority=100,
                    required=True,
                    token_cost=8,
                )
            ]
            items.extend(
                _fact_item(key, fact_metadata.get(key, {}))
                for key in selected
                if key in fact_metadata
            )
            items.extend(
                ContextItem(
                    item_id=f"noise:{index}",
                    kind="historical_context",
                    content=f"noise context {index}",
                    section="memory",
                    instruction_class="historical_quote",
                    priority=1,
                    token_cost=profile.noise_token_cost,
                )
                for index in range(profile.noise_items)
            )
            built = builder.build("base persona", items)
            retained = {
                item.item_id.removeprefix("assertion:")
                for item in built.items
                if item.item_id.startswith("assertion:")
            }
            if expected:
                relevant = len(retained & set(expected))
                recall = relevant / len(set(expected))
                passed = recall == 1.0
            else:
                relevant = 0
                recall = 1.0
                passed = not retained
            case_results.append(
                {
                    "case_id": str(case["id"]),
                    "passed": passed,
                    "context_recall": round(recall, 4),
                    "expected_count": len(set(expected)),
                    "retained_count": len(retained),
                    "retained_keys": sorted(retained),
                    "dropped_ids": built.dropped_ids,
                    "policy_retained": "response.policy" in built.included_ids,
                }
            )

        probe_results: list[dict[str, Any]] = []
        for probe in normalized_probes:
            selected = tuple(str(key) for key in probe.get("selected_keys", ()))
            targets = {str(key) for key in probe.get("important_keys", ())}
            items = [
                ContextItem(
                    item_id="response.policy",
                    kind="response_policy",
                    content="response policy",
                    section="system",
                    instruction_class="system_rule",
                    priority=100,
                    required=True,
                    token_cost=8,
                )
            ]
            items.extend(
                _fact_item(key, fact_metadata.get(key, {}))
                for key in selected
                if key in fact_metadata
            )
            items.extend(
                ContextItem(
                    item_id=f"probe-noise:{index}",
                    kind="historical_context",
                    content=f"probe noise {index}",
                    section="memory",
                    instruction_class="historical_quote",
                    priority=1,
                    token_cost=profile.noise_token_cost,
                )
                for index in range(profile.noise_items)
            )
            built = builder.build("base persona", items)
            retained = {
                item.item_id.removeprefix("assertion:")
                for item in built.items
                if item.item_id.startswith("assertion:")
            }
            hits = len(retained & targets)
            probe_results.append(
                {
                    "probe_id": str(probe["id"]),
                    "passed": hits == len(targets),
                    "target_recall": round(hits / max(1, len(targets)), 4),
                    "target_count": len(targets),
                    "retained_keys": sorted(retained),
                    "dropped_ids": built.dropped_ids,
                    "policy_retained": "response.policy" in built.included_ids,
                }
            )

        all_cases = case_results + probe_results
        policy_retention = all(bool(item["policy_retained"]) for item in all_cases)
        profile_results[profile.id] = {
            "max_tokens": profile.max_tokens,
            "noise_items": profile.noise_items,
            "cases": len(case_results),
            "passed": sum(bool(item["passed"]) for item in case_results),
            "failed": sum(not bool(item["passed"]) for item in case_results),
            "accuracy": round(
                sum(bool(item["passed"]) for item in case_results)
                / max(1, len(case_results)),
                4,
            ),
            "context_recall": round(
                sum(float(item["context_recall"]) for item in case_results)
                / max(1, len(case_results)),
                4,
            ),
            "abstain_safety": round(
                sum(
                    bool(item["passed"])
                    for item in case_results
                    if int(item["expected_count"]) == 0
                )
                / max(1, sum(int(item["expected_count"]) == 0 for item in case_results)),
                4,
            ),
            "importance_cases": len(probe_results),
            "importance_target_recall": round(
                sum(float(item["target_recall"]) for item in probe_results)
                / max(1, len(probe_results)),
                4,
            ),
            "required_policy_retention": 1.0 if policy_retention else 0.0,
            "dropped_items": sum(
                len(item.get("dropped_ids", ())) for item in all_cases
            ),
            "case_ids": [str(item["case_id"]) for item in case_results],
            "failed_case_ids": [
                str(item["case_id"])
                for item in case_results
                if not item["passed"]
            ],
            "probe_ids": [str(item["probe_id"]) for item in probe_results],
            "failed_probe_ids": [
                str(item["probe_id"])
                for item in probe_results
                if not item["passed"]
            ],
        }

    return {
        "profiles": profile_results,
        "profile_ids": profile_ids,
        "metric_mode": "context_selection_structural_v1",
    }
