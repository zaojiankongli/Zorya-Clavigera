"""Content-free aggregation for the 11.5 shared-project lifecycle evaluation."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

SHARED_PROJECT_LIFECYCLE_METRIC_MODE = "shared_project_lifecycle_v1"

SHARED_PROJECT_LIFECYCLE_SCENARIOS = frozenset(
    {
        "create_and_resume",
        "evidence_completion",
        "unexecuted_companion_not_complete",
        "decision_question_next_step",
        "bounded_history",
        "agreement_supersede",
        "forget_source_propagation",
        "initiative_preemption",
        "initiative_multi_day_timeline",
        "companion_consent_gate",
        "companion_revoke_stops_writes",
        "companion_restart_resume",
        "due_intention_producer",
    }
)

SHARED_PROJECT_LIFECYCLE_CHECKS: dict[str, frozenset[str]] = {
    "create_and_resume": frozenset(
        {
            "project_created",
            "paused_state_persisted",
            "resume_restores_next_step",
            "resume_restores_artifact",
        }
    ),
    "evidence_completion": frozenset(
        {
            "completed_contribution_has_evidence",
            "completed_artifact_has_evidence",
            "actor_is_preserved",
        }
    ),
    "unexecuted_companion_not_complete": frozenset(
        {
            "completion_without_evidence_rejected",
            "proposal_remains_non_completed",
        }
    ),
    "decision_question_next_step": frozenset(
        {
            "question_is_open",
            "decision_is_recorded",
            "next_step_waiting_on_is_explicit",
        }
    ),
    "bounded_history": frozenset(
        {
            "bounded_versions_returned",
            "artifact_count_is_complete",
            "latest_version_restored",
        }
    ),
    "agreement_supersede": frozenset(
        {
            "replacement_created",
            "stale_agreement_not_active",
            "agreement_revision_is_present",
        }
    ),
    "forget_source_propagation": frozenset(
        {
            "project_invalidated",
            "project_artifacts_hidden",
            "episode_invalidated",
            "agreement_invalidated",
            "initiative_cancelled",
        }
    ),
    "initiative_preemption": frozenset(
        {
            "candidate_deferred_by_user_turn",
            "preempt_count_recorded",
            "proposed_view_empty_after_turn",
            "candidate_not_lost_for_later_surfacing",
        }
    ),
    "initiative_multi_day_timeline": frozenset(
        {
            "quiet_hours_block_night_surface",
            "daytime_surface_within_budget_allowed",
            "daily_budget_blocks_same_day_excess",
            "quiet_hours_block_late_evening_surface",
            "budget_resets_next_morning",
            "preempted_candidate_resurfaces_after_user_turn",
        }
    ),
    "companion_consent_gate": frozenset(
        {
            "consent_default_closed",
            "grant_enables_creation",
            "owner_recorded",
            "listing_separates_owners",
        }
    ),
    "companion_revoke_stops_writes": frozenset(
        {
            "revoke_blocks_companion_write",
            "user_write_unaffected",
            "project_still_readable",
        }
    ),
    "companion_restart_resume": frozenset(
        {
            "companion_artifact_has_evidence",
            "next_step_restored_after_restart",
            "owner_restored_after_restart",
        }
    ),
    "due_intention_producer": frozenset(
        {
            "candidate_proposed_with_source",
            "no_duplicate_on_rerun",
            "forget_cancels_candidate_and_intention",
        }
    ),
}


def _inventory(rows: Sequence[Mapping[str, Any]], *, id_key: str = "id") -> dict[str, Any]:
    case_ids = [str(row[id_key]) for row in rows]
    passed_ids = [str(row[id_key]) for row in rows if bool(row["passed"])]
    return {
        "cases": len(rows),
        "passed": len(passed_ids),
        "failed": len(rows) - len(passed_ids),
        "accuracy": round(len(passed_ids) / max(1, len(rows)), 4),
        "case_ids": case_ids,
        "failed_case_ids": [case_id for case_id in case_ids if case_id not in passed_ids],
    }


def summarize_shared_project_lifecycle(
    observations: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Validate and aggregate evaluator observations without retaining content."""

    normalized: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    checks_by_id: dict[str, list[dict[str, Any]]] = {}
    scenarios: dict[str, list[dict[str, Any]]] = {}

    for observation in observations:
        case_id = observation.get("id")
        scenario = observation.get("scenario")
        raw_checks = observation.get("checks")
        if (
            not isinstance(case_id, str)
            or not case_id.strip()
            or case_id in seen_ids
            or not isinstance(scenario, str)
            or scenario not in SHARED_PROJECT_LIFECYCLE_SCENARIOS
            or not isinstance(raw_checks, Sequence)
            or isinstance(raw_checks, (str, bytes))
        ):
            raise ValueError("shared project observation has invalid identity")
        seen_ids.add(case_id)
        allowed = SHARED_PROJECT_LIFECYCLE_CHECKS[scenario]
        checks: list[dict[str, Any]] = []
        check_ids: set[str] = set()
        for raw_check in raw_checks:
            if not isinstance(raw_check, Mapping):
                raise ValueError("shared project checks must be objects")
            check_id = raw_check.get("id")
            if (
                not isinstance(check_id, str)
                or not check_id.strip()
                or check_id in check_ids
                or check_id not in allowed
                or type(raw_check.get("passed")) is not bool
                or not isinstance(raw_check.get("expected"), str)
                or not str(raw_check["expected"]).strip()
                or not isinstance(raw_check.get("actual"), str)
                or not str(raw_check["actual"]).strip()
            ):
                raise ValueError("shared project check is invalid")
            check_ids.add(check_id)
            check = {
                "id": check_id,
                "passed": raw_check["passed"],
                "expected": raw_check["expected"],
                "actual": raw_check["actual"],
            }
            checks.append(check)
            checks_by_id.setdefault(check_id, []).append(
                {"case_id": case_id, "passed": raw_check["passed"]}
            )
        if check_ids != allowed:
            raise ValueError(f"shared project checks do not match scenario: {scenario}")
        passed = all(bool(check["passed"]) for check in checks)
        normalized_case = {
            "id": case_id,
            "scenario": scenario,
            "passed": passed,
            "failed_check_ids": [check["id"] for check in checks if not check["passed"]],
            "checks": checks,
        }
        normalized.append(normalized_case)
        scenarios.setdefault(scenario, []).append({"id": case_id, "passed": passed})

    return {
        "metric_mode": SHARED_PROJECT_LIFECYCLE_METRIC_MODE,
        **_inventory(normalized),
        "by_scenario": {
            scenario: _inventory(rows) for scenario, rows in sorted(scenarios.items())
        },
        "checks": {
            check_id: _inventory(rows, id_key="case_id")
            for check_id, rows in sorted(checks_by_id.items())
        },
        "case_diagnostics": normalized,
    }
