from __future__ import annotations

import copy
import json
import os
import subprocess
import sys

import pytest

from sora.evaluation import (
    CORE_ROOT,
    REPO_ROOT,
    _parse_runtime_lifecycle_metrics_json,
)
from sora.evaluation_data import (
    load_runtime_memory_lifecycle_dataset,
    parse_runtime_memory_lifecycle_dataset,
)
from sora.runtime.lifecycle_eval import summarize_runtime_memory_lifecycle


def test_runtime_lifecycle_dataset_is_versioned_and_allowlisted() -> None:
    path = REPO_ROOT / "evals" / "runtime_memory_lifecycle_v1.json"
    dataset = load_runtime_memory_lifecycle_dataset(path)

    assert dataset.dataset_id == "sora-runtime-memory-lifecycle-v1"
    assert dataset.version == 3
    assert dataset.case_count == 5
    assert [case.id for case in dataset.cases] == [
        "LIFE-01",
        "LIFE-02",
        "LIFE-03",
        "LIFE-04",
        "LIFE-05",
    ]
        # 175 = persona base (~120 est) + memory.policy + the critical boundary
    # fact; tight enough that no noise item fits.
    assert dataset.cases[-2].context_max_tokens == 175
    assert dataset.cases[-1].scenario == "relationship_agreement_revision"

    invalid = json.loads(path.read_text(encoding="utf-8"))
    invalid["cases"][0]["checks"].append("unknown_check")
    with pytest.raises(ValueError, match="must match scenario"):
        parse_runtime_memory_lifecycle_dataset(invalid)


def test_runtime_lifecycle_summary_is_content_free_and_rejects_missing_checks() -> None:
    observation = {
        "id": "LIFE-01",
        "scenario": "correction_next_turn",
        "checks": [
            {
                "id": "current_prompt_uses_latest",
                "passed": True,
                "expected": "latest nickname in prompt",
                "actual": "present",
            },
            {
                "id": "stale_prompt_absent",
                "passed": True,
                "expected": "stale nickname absent",
                "actual": "absent",
            },
            {
                "id": "retrieval_returns_latest",
                "passed": True,
                "expected": "latest nickname selected",
                "actual": "latest",
            },
        ],
    }
    summary = summarize_runtime_memory_lifecycle((observation,))

    assert summary["metric_mode"] == "runtime_memory_lifecycle_v1"
    assert summary["accuracy"] == 1.0
    assert summary["case_diagnostics"][0]["failed_check_ids"] == []
    serialized = json.dumps(summary, ensure_ascii=False)
    assert "阿策" not in serialized and "小策" not in serialized

    missing = copy.deepcopy(observation)
    missing["checks"].pop()
    with pytest.raises(ValueError, match="do not match scenario"):
        summarize_runtime_memory_lifecycle((missing,))


def test_runtime_lifecycle_metrics_parser_rejects_inconsistent_inventory() -> None:
    valid = {
        "dataset_id": "sora-runtime-memory-lifecycle-v1",
        "dataset_version": 1,
        "dataset_case_count": 1,
        "metric_mode": "runtime_memory_lifecycle_v1",
        "cases": 1,
        "passed": 1,
        "failed": 0,
        "accuracy": 1.0,
        "case_ids": ["LIFE-01"],
        "failed_case_ids": [],
        "by_scenario": {
            "correction_next_turn": {
                "cases": 1,
                "passed": 1,
                "failed": 0,
                "accuracy": 1.0,
                "case_ids": ["LIFE-01"],
                "failed_case_ids": [],
            }
        },
        "checks": {
            "current_prompt_uses_latest": {
                "cases": 1,
                "passed": 1,
                "failed": 0,
                "accuracy": 1.0,
                "case_ids": ["LIFE-01"],
                "failed_case_ids": [],
            }
        },
        "case_diagnostics": [
            {
                "id": "LIFE-01",
                "scenario": "correction_next_turn",
                "passed": True,
                "failed_check_ids": [],
                "checks": [
                    {
                        "id": "current_prompt_uses_latest",
                        "passed": True,
                        "expected": "pass",
                        "actual": "pass",
                    }
                ],
            }
        ],
    }
    assert (
        _parse_runtime_lifecycle_metrics_json(
            "RUNTIME_LIFECYCLE_METRICS " + json.dumps(valid)
        )
        == valid
    )
    invalid = {**valid, "failed": 1}
    assert (
        _parse_runtime_lifecycle_metrics_json(
            "RUNTIME_LIFECYCLE_METRICS " + json.dumps(invalid)
        )
        is None
    )


def test_eval_all_runs_real_runtime_memory_lifecycle(tmp_path) -> None:
    report_path = tmp_path / "runtime-lifecycle-report.json"
    completed = subprocess.run(
        [
            sys.executable,
            str(CORE_ROOT / "scripts" / "eval_all.py"),
            "--only",
            "c1-runtime-memory-lifecycle",
            "--json-out",
            str(report_path),
        ],
        cwd=CORE_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        timeout=120,
        check=False,
    )

    assert completed.returncode == 0, completed.stdout + "\n" + completed.stderr
    report = json.loads(report_path.read_text(encoding="utf-8"))
    evaluation = report["evaluations"][0]
    assert evaluation["status"] == "PASS"
    assert evaluation["passed"] == evaluation["expected_cases"] == 5
    assert evaluation["metrics"]["accuracy"] == 1.0
    assert evaluation["metrics"]["by_scenario"]["forget_context_and_retrieval"][
        "accuracy"
    ] == 1.0
    assert evaluation["metrics"]["by_scenario"]["relationship_agreement_revision"][
        "accuracy"
    ] == 1.0
    assert "RUNTIME_MEMORY_LIFECYCLE_OK 5/5" in evaluation["stdout"]
