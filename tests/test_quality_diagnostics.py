from __future__ import annotations

import copy

import pytest

from sora.quality_diagnostics import (
    DEFAULT_QUALITY_DIAGNOSTIC_REGISTRY,
    DEFAULT_REGRESSION_POLICY_REGISTRY,
    QualityDiagnosticRegistry,
    QualityDiagnosticSpec,
    build_offline_trend,
    project_quality_diagnostics,
)


def _profile() -> dict[str, object]:
    metrics = {
        "c1-memory-retrieval-quality": {
            "component": "C1",
            "metrics": {
                "strict_accuracy": 1.0,
                "retrieval_stages": {
                    "candidate_pool": {"relevant_recall": 0.9},
                    "policy_filter": {"relevant_recall": 1.0},
                    "final_selection": {"relevant_recall": 1.0},
                    "ranker": {"reranked_mrr": 0.95},
                "vector_rerank": {"accuracy": 1.0},
                "context_budget": {
                    "profiles": {
                        "default": {
                            "context_recall": 1.0,
                            "abstain_safety": 1.0,
                            "importance_target_recall": 1.0,
                            "required_policy_retention": 1.0,
                        },
                        "stress": {
                            "context_recall": 0.95,
                            "abstain_safety": 1.0,
                            "importance_target_recall": 1.0,
                            "required_policy_retention": 1.0,
                        },
                    }
                },
                "runtime_context_budget": {
                    "profiles": {
                        "default": {
                            "context_recall": 1.0,
                            "abstain_safety": 1.0,
                            "importance_target_recall": 1.0,
                            "required_policy_retention": 1.0,
                        },
                        "stress": {
                            "context_recall": 0.95,
                            "abstain_safety": 1.0,
                            "importance_target_recall": 1.0,
                            "required_policy_retention": 1.0,
                        },
                    }
                },
                },
                "salience_contract": {"accuracy": 1.0, "cases": 29},
                "importance_recall_at_k": 1.0,
                "importance_pairwise_precedence": {
                    "baseline_accuracy": 0.0,
                    "business_accuracy": 1.0,
                    "by_cohort": {
                        "likes": {
                            "baseline_accuracy": 0.0,
                            "business_accuracy": 1.0,
                        }
                    },
                },
            },
        }
    }
    return {
        "quality": {
            "generated_at": "2026-09-25T00:00:00+00:00",
            "summary": {"failed": 0},
            "metrics": metrics,
        },
        "performance": {
            "suite": {
                "summary": {"passed": 18, "failed": 0},
            }
        },
    }


def test_quality_diagnostics_project_registered_paths_and_missing_state() -> None:
    projected = project_quality_diagnostics(_profile())
    by_id = {item["id"]: item for item in projected["diagnostics"]}

    assert by_id["c1.strict_accuracy"]["value"] == 1.0
    assert by_id["c1.retrieval.candidate_recall"]["value"] == 0.9
    assert by_id["c1.salience.contract_cases"]["value"] == 29
    assert by_id["c1.hit_at_1"]["status"] == "missing"
    assert by_id["c1.context.stress_recall"]["value"] == 0.95
    assert by_id["c1.context.required_policy_retention"]["value"] == 1.0
    assert by_id["c1.context.runtime.stress_recall"]["value"] == 0.95
    assert by_id["c1.context.runtime.required_policy_retention"]["value"] == 1.0
    assert by_id["c1.importance.pairwise.business_by_cohort"]["cohorts"] == {
        "likes": 1.0
    }


def test_runtime_lifecycle_diagnostics_project_scenario_metrics() -> None:
    profile = _profile()
    profile["quality"]["metrics"]["c1-runtime-memory-lifecycle"] = {
        "metrics": {
            "accuracy": 1.0,
            "by_scenario": {
                "correction_next_turn": {"accuracy": 1.0},
                "forget_context_and_retrieval": {"accuracy": 1.0},
                "late_evidence": {"accuracy": 1.0},
                "critical_boundary_budget": {"accuracy": 1.0},
                "relationship_agreement_revision": {"accuracy": 1.0},
            },
            "failed_case_ids": [],
        }
    }

    projected = project_quality_diagnostics(profile)
    by_id = {item["id"]: item for item in projected["diagnostics"]}

    assert by_id["c1.runtime_lifecycle.accuracy"]["value"] == 1.0
    assert by_id["c1.runtime_lifecycle.forget"]["value"] == 1.0
    assert by_id["c1.runtime_lifecycle.critical_boundary"]["value"] == 1.0
    assert by_id["c1.runtime_lifecycle.relationship_agreement"]["value"] == 1.0
    assert projected["failure_samples"]["count"] == 0


def test_quality_diagnostic_registry_is_immutable_and_trend_is_series_oriented() -> None:
    custom = QualityDiagnosticSpec(
        "custom.metric",
        "Custom",
        "c1-memory-retrieval-quality",
        ("strict_accuracy",),
        "custom",
    )
    registry = DEFAULT_QUALITY_DIAGNOSTIC_REGISTRY.register(custom)
    assert all(spec.id != custom.id for spec in DEFAULT_QUALITY_DIAGNOSTIC_REGISTRY.specs)
    before = _profile()
    after = copy.deepcopy(before)
    after["quality"]["metrics"]["c1-memory-retrieval-quality"]["metrics"][
        "retrieval_stages"
    ]["candidate_pool"]["relevant_recall"] = 0.8
    trend = build_offline_trend(
        [before, after],
        labels=("before", "after"),
        registry=registry,
    )

    assert trend["report_type"] == "offline-trend"
    assert [item["label"] for item in trend["series"]] == ["before", "after"]
    assert trend["series"][0]["diagnostics"]["custom.metric"]["value"] == 1.0
    comparison = trend["comparisons"][0]
    assert comparison["regression_count"] == 1
    assert comparison["regressions"][0]["id"] == "c1.retrieval.candidate_recall"
    assert comparison["regressions"][0]["severity"] == "gate"
    assert trend["gate_failures"][0]["id"] == "c1.retrieval.candidate_recall"
    assert trend["advisory_regressions"] == []
    assert DEFAULT_REGRESSION_POLICY_REGISTRY.severity_for("c1.mrr") == "advisory"


def test_quality_diagnostic_registry_rejects_duplicate_ids_and_bad_trend_labels() -> None:
    spec = QualityDiagnosticSpec("same", "Same", "c1", ("value",), "test")
    with pytest.raises(ValueError, match="diagnostic ids must be unique"):
        QualityDiagnosticRegistry.from_specs((spec, spec))
    with pytest.raises(ValueError, match="labels must match"):
        build_offline_trend([_profile()], labels=("one", "two"))


def test_failure_samples_are_compact_and_trend_reports_new_evidence() -> None:
    before = _profile()
    after = copy.deepcopy(before)
    after["quality"]["metrics"]["c1-memory-retrieval-quality"]["metrics"][
        "salience_contract"
    ]["failed_case_ids"] = ["SAL-FAIL-01"]

    projected = project_quality_diagnostics(after)
    assert projected["failure_samples"]["count"] == 1
    assert projected["failure_samples"]["samples"][0]["case_id"] == "SAL-FAIL-01"

    trend = build_offline_trend([before, after], labels=("before", "after"))
    delta = trend["comparisons"][0]["failure_sample_delta"]
    assert delta["new"] == [
        [
            "c1-memory-retrieval-quality",
            "salience_contract.failed_case_ids",
            "SAL-FAIL-01",
            "failed_case",
        ]
    ]
