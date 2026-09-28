from __future__ import annotations

import pytest

from sora.runtime.context_eval import (
    ContextBudgetEvalProfile,
    evaluate_context_budget,
    evaluate_runtime_context_budget,
    summarize_context_trace,
)


def _inputs():
    return (
        {"id": "RET-01", "expected_keys": ("important",), "selected_keys": ("important",)},
        {"id": "RET-02", "expected_keys": (), "selected_keys": ()},
    )


def test_context_budget_eval_accepts_generators_and_preserves_required_facts() -> None:
    metrics = evaluate_context_budget(
        cases=(case for case in _inputs()),
        importance_probes=(
            probe
            for probe in (
                {
                    "id": "IMP-01",
                    "important_keys": ("important",),
                    "selected_keys": ("important",),
                },
            )
        ),
        fact_metadata={"important": {"confidence": 0.2, "importance_tier": "critical"}},
        profiles=(ContextBudgetEvalProfile("stress", 64, 4),),
    )

    stress = metrics["profiles"]["stress"]
    assert stress["cases"] == 2
    assert stress["accuracy"] == 1.0
    assert stress["abstain_safety"] == 1.0
    assert stress["importance_target_recall"] == 1.0
    assert stress["required_policy_retention"] == 1.0
    assert stress["dropped_items"] > 0


def test_context_budget_eval_rejects_duplicate_profile_ids() -> None:
    with pytest.raises(ValueError, match="profile ids must be unique"):
        evaluate_context_budget(
            cases=(),
            importance_probes=(),
            fact_metadata={},
            profiles=(
                ContextBudgetEvalProfile("same", 64, 0),
                ContextBudgetEvalProfile("same", 128, 0),
            ),
        )


def test_runtime_context_trace_projection_is_content_free_and_tracks_required_ids() -> None:
    summary = summarize_context_trace(
        {
            "included_ids": ["memory.policy", "assertion:important"],
            "dropped_ids": ["assertion:routine"],
            "budget_status": "within_budget",
            "items": [{"id": "assertion:important", "content": "must not leak"}],
        },
        expected_ids=("assertion:important",),
        important_ids=("assertion:important",),
        required_ids=("memory.policy",),
    )

    assert summary["passed"] is True
    assert summary["context_recall"] == 1.0
    assert summary["target_recall"] == 1.0
    assert summary["required_retention"] == 1.0
    assert summary["dropped_ids"] == ["assertion:routine"]
    assert "content" not in summary


def test_runtime_context_budget_aggregates_case_and_probe_traces() -> None:
    metrics = evaluate_runtime_context_budget(
        traces_by_profile={
            "stress": {
                "RET-01": {
                    "included_ids": ["memory.policy", "assertion:a1"],
                    "dropped_ids": ["assertion:a2"],
                    "budget_status": "within_budget",
                },
                "RET-02": {
                    "included_ids": ["response.abstain"],
                    "dropped_ids": [],
                    "budget_status": "within_budget",
                },
                "IMP-01": {
                    "included_ids": ["memory.policy", "assertion:a1"],
                    "dropped_ids": [],
                    "budget_status": "within_budget",
                },
            }
        },
        cases=(
            {"id": "RET-01", "expected_keys": ("important",)},
            {"id": "RET-02", "expected_keys": ()},
        ),
        importance_probes=(
            {"id": "IMP-01", "important_keys": ("important",)},
        ),
        fact_ids={"important": "a1"},
        required_policy_by_case={
            "RET-01": ("memory.policy",),
            "RET-02": ("response.abstain",),
        },
    )

    stress = metrics["profiles"]["stress"]
    assert metrics["metric_mode"] == "context_selection_runtime_trace_v1"
    assert stress["accuracy"] == 1.0
    assert stress["abstain_safety"] == 1.0
    assert stress["importance_target_recall"] == 1.0
    assert stress["required_policy_retention"] == 1.0
    assert stress["dropped_items"] == 1
    assert stress["case_diagnostics"][0]["case_id"] == "RET-01"
    assert stress["probe_diagnostics"][0]["probe_id"] == "IMP-01"


def test_runtime_context_budget_rejects_trace_from_the_wrong_profile() -> None:
    metrics = evaluate_runtime_context_budget(
        traces_by_profile={
            "stress": {
                "RET-01": {
                    "profile_id": "default",
                    "included_ids": ["assertion:a1"],
                    "dropped_ids": [],
                }
            }
        },
        cases=({"id": "RET-01", "expected_keys": ("important",)},),
        importance_probes=(),
        fact_ids={"important": "a1"},
    )

    case = metrics["profiles"]["stress"]["case_diagnostics"][0]
    assert case["profile_mismatch"] is True
    assert case["passed"] is False
