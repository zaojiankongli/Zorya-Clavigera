"""Pure aggregation helpers for real runtime memory-lifecycle evaluations.

The evaluator itself drives a real ``RunController`` and SQLite fixture.  This
module deliberately contains only the content-free result contract so future
lifecycle scenarios can be added without coupling the catalog to SQL or model
fixtures.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

RUNTIME_MEMORY_LIFECYCLE_METRIC_MODE = "runtime_memory_lifecycle_v1"

RUNTIME_MEMORY_LIFECYCLE_SCENARIOS = frozenset(
    {
        "correction_next_turn",
        "forget_context_and_retrieval",
        "late_evidence",
        "critical_boundary_budget",
        "relationship_agreement_revision",
    }
)

RUNTIME_MEMORY_LIFECYCLE_CHECKS: dict[str, frozenset[str]] = {
    "correction_next_turn": frozenset(
        {
            "current_prompt_uses_latest",
            "stale_prompt_absent",
            "retrieval_returns_latest",
        }
    ),
    "forget_context_and_retrieval": frozenset(
        {
            "forget_succeeds",
            "retrieval_empty_after_forget",
            "prompt_context_absent_after_forget",
            "history_context_absent_after_forget",
        }
    ),
    "late_evidence": frozenset(
        {
            "current_retrieval_survives_late_evidence",
            "late_assertion_is_superseded",
            "current_prompt_uses_latest",
            "stale_prompt_absent",
        }
    ),
    "critical_boundary_budget": frozenset(
        {
            "stress_profile_applied",
            "stress_dropped_noise",
            "critical_boundary_retained",
            "memory_policy_retained",
        }
    ),
    "relationship_agreement_revision": frozenset(
        {
            "agreement_supersede_accepted",
            "current_agreement_in_prompt",
            "stale_agreement_absent_from_prompt",
            "active_agreement_view_is_current_only",
        }
    ),
}


def _inventory(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    case_ids = [str(row["id"]) for row in rows]
    passed_ids = [str(row["id"]) for row in rows if bool(row["passed"])]
    failed_ids = [case_id for case_id in case_ids if case_id not in passed_ids]
    return {
        "cases": len(rows),
        "passed": len(passed_ids),
        "failed": len(failed_ids),
        "accuracy": round(len(passed_ids) / max(1, len(rows)), 4),
        "case_ids": case_ids,
        "failed_case_ids": failed_ids,
    }


def _check_inventory(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    passed = sum(bool(row["passed"]) for row in rows)
    case_ids = [str(row["case_id"]) for row in rows]
    return {
        "cases": len(rows),
        "passed": passed,
        "failed": len(rows) - passed,
        "accuracy": round(passed / max(1, len(rows)), 4),
        "case_ids": case_ids,
        "failed_case_ids": [
            str(row["case_id"]) for row in rows if not bool(row["passed"])
        ],
    }


def summarize_runtime_memory_lifecycle(
    observations: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Summarize content-free lifecycle observations into a stable metric.

    ``observations`` is intentionally a small allow-listed shape produced by
    the evaluator: each row has ``id``, ``scenario`` and a sequence of checks
    with ``id``, ``passed``, ``expected`` and ``actual``.  Raw prompt, message,
    assertion and evidence text must not be passed here.
    """

    normalized: list[dict[str, Any]] = []
    case_ids: set[str] = set()
    checks_by_id: dict[str, list[dict[str, Any]]] = {}
    scenarios: dict[str, list[dict[str, Any]]] = {}

    for observation in observations:
        case_id = observation.get("id")
        scenario = observation.get("scenario")
        raw_checks = observation.get("checks")
        if (
            not isinstance(case_id, str)
            or not case_id.strip()
            or case_id in case_ids
            or not isinstance(scenario, str)
            or scenario not in RUNTIME_MEMORY_LIFECYCLE_SCENARIOS
            or not isinstance(raw_checks, Sequence)
            or isinstance(raw_checks, (str, bytes))
        ):
            raise ValueError("runtime lifecycle observation has invalid identity")
        case_ids.add(case_id)
        allowed_checks = RUNTIME_MEMORY_LIFECYCLE_CHECKS[scenario]
        checks: list[dict[str, Any]] = []
        check_ids: set[str] = set()
        for raw_check in raw_checks:
            if not isinstance(raw_check, Mapping):
                raise ValueError("runtime lifecycle checks must be objects")
            check_id = raw_check.get("id")
            if (
                not isinstance(check_id, str)
                or not check_id.strip()
                or check_id in check_ids
                or check_id not in allowed_checks
                or type(raw_check.get("passed")) is not bool
            ):
                raise ValueError("runtime lifecycle check is invalid")
            expected = raw_check.get("expected")
            actual = raw_check.get("actual")
            if (
                not isinstance(expected, str)
                or not expected.strip()
                or not isinstance(actual, str)
                or not actual.strip()
            ):
                raise ValueError("runtime lifecycle check labels must be non-empty")
            check_ids.add(check_id)
            checks.append(
                {
                    "id": check_id,
                    "passed": raw_check["passed"],
                    "expected": expected,
                    "actual": actual,
                }
            )
            checks_by_id.setdefault(check_id, []).append(
                {
                    "case_id": case_id,
                    "passed": raw_check["passed"],
                }
            )
        if check_ids != allowed_checks:
            raise ValueError(
                f"runtime lifecycle checks do not match scenario: {scenario}"
            )
        case_passed = all(bool(check["passed"]) for check in checks)
        normalized_case = {
            "id": case_id,
            "scenario": scenario,
            "passed": case_passed,
            "failed_check_ids": [
                str(check["id"]) for check in checks if not bool(check["passed"])
            ],
            "checks": checks,
        }
        normalized.append(normalized_case)
        scenarios.setdefault(scenario, []).append(
            {
                "id": case_id,
                "passed": case_passed,
            }
        )

    return {
        "metric_mode": RUNTIME_MEMORY_LIFECYCLE_METRIC_MODE,
        **_inventory(normalized),
        "by_scenario": {
            scenario: _inventory(rows)
            for scenario, rows in scenarios.items()
        },
        "checks": {
            check_id: _check_inventory(rows)
            for check_id, rows in sorted(checks_by_id.items())
        },
        "case_diagnostics": normalized,
    }
