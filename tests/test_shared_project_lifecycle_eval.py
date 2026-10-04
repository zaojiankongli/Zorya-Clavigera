from __future__ import annotations

import json
from pathlib import Path

import pytest

from sora.application.shared_project_eval import summarize_shared_project_lifecycle
from sora.evaluation import _parse_shared_project_metrics_json
from sora.evaluation_data import (
    load_shared_project_lifecycle_dataset,
    parse_shared_project_lifecycle_dataset,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_shared_project_dataset_is_versioned_and_allowlisted() -> None:
    dataset = load_shared_project_lifecycle_dataset(
        REPO_ROOT / "evals" / "shared_project_lifecycle_v1.json"
    )
    assert dataset.dataset_id == "sora-shared-project-lifecycle-v1"
    assert dataset.version == 5
    assert dataset.case_count == 13
    assert [case.id for case in dataset.cases] == [
        "SP-01",
        "SP-02",
        "SP-03",
        "SP-04",
        "SP-05",
        "SP-06",
        "SP-07",
        "SP-08",
        "SP-09",
        "SP-10",
        "SP-11",
        "SP-12",
        "SP-13",
    ]


def test_shared_project_summary_rejects_unknown_checks_and_keeps_content_out() -> None:
    observation = {
        "id": "SP-01",
        "scenario": "create_and_resume",
        "checks": [
            {
                "id": check_id,
                "passed": True,
                "expected": "pass",
                "actual": "pass",
            }
            for check_id in (
                "project_created",
                "paused_state_persisted",
                "resume_restores_next_step",
                "resume_restores_artifact",
            )
        ],
    }
    summary = summarize_shared_project_lifecycle((observation,))
    assert summary["accuracy"] == 1.0
    assert "第一章" not in json.dumps(summary, ensure_ascii=False)

    invalid = json.loads(
        (REPO_ROOT / "evals" / "shared_project_lifecycle_v1.json").read_text(
            encoding="utf-8"
        )
    )
    invalid["cases"][0]["checks"].append("unknown_check")
    with pytest.raises(ValueError, match="do not match scenario"):
        parse_shared_project_lifecycle_dataset(invalid)


def test_shared_project_metrics_parser_validates_inventory() -> None:
    output = (
        "SHARED_PROJECT_METRICS "
        + json.dumps(
            {
                "metric_mode": "shared_project_lifecycle_v1",
                "dataset_id": "sora-shared-project-lifecycle-v1",
                "dataset_version": 1,
                "dataset_case_count": 0,
                "cases": 0,
                "passed": 0,
                "failed": 0,
                "accuracy": 0.0,
                "case_ids": [],
                "failed_case_ids": [],
                "by_scenario": {},
                "checks": {},
                "case_diagnostics": [],
            }
        )
    )
    assert (
        _parse_shared_project_metrics_json(
            output,
            expected_dataset_id="sora-shared-project-lifecycle-v1",
            expected_dataset_version=1,
            expected_dataset_case_count=0,
        )
        is None
    )
