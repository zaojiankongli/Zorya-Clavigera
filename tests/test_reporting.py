from __future__ import annotations

import pytest

from sora.reporting import compose_offline_profile


def _quality_report() -> dict[str, object]:
    return {
        "schema_version": 1,
        "application_version": "test",
        "git_revision": "abc123",
        "selection": {"selected_ids": ["c1"], "components": ["C1"]},
        "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0},
        "by_component": {"C1": {"total": 1, "passed": 1, "failed": 0, "skipped": 0}},
        "evaluations": [
            {
                "id": "c1",
                "component": "C1",
                "status": "PASS",
                "version": "test",
                "diagnostic_metrics": ["retrieval_stages"],
                "metrics": {
                    "retrieval_stages": {
                        "importance": {"pairwise": {"accuracy": 1.0}}
                    }
                },
            }
        ],
    }


def _performance_report() -> dict[str, object]:
    return {
        "schema_version": 1,
        "measurement": {
            "id": "sql-attribution",
            "performance_component": "cognition",
            "provider": "disabled",
        },
        "baseline": {"statements_total": 10},
    }


def _performance_suite() -> dict[str, object]:
    return {
        "schema_version": 1,
        "report_type": "performance-suite",
        "profile": {"quick": True, "selected_ids": ["prompt-assembly"]},
        "summary": {
            "selected": 1,
            "passed": 1,
            "failed": 0,
            "skipped": 0,
            "missing": 0,
            "gating_failures": 0,
        },
        "gating_failures": [],
        "results": [
            {
                "id": "prompt-assembly",
                "script": "prompt_assembly.py",
                "component": "ai-runtime",
                "gates": False,
                "long_running": False,
                "status": "PASS",
            }
        ],
    }


def test_offline_profile_keeps_quality_and_performance_taxonomies_separate() -> None:
    profile = compose_offline_profile(
        _quality_report(),
        [_performance_report()],
        performance_suite=_performance_suite(),
    )

    assert profile["profile"] == "offline-v1"
    assert profile["quality"]["by_component"]["C1"]["passed"] == 1
    assert profile["quality"]["selection"]["components"] == ["C1"]
    assert profile["quality"]["metrics"]["c1"]["metrics"]["retrieval_stages"][
        "importance"
    ]["pairwise"]["accuracy"] == 1.0
    diagnostics = profile["quality"]["diagnostics"]
    assert diagnostics["registry_size"] >= 1
    assert diagnostics["diagnostics"][0]["status"] == "missing"
    assert profile["performance"]["measurements"]["sql-attribution"]["report"][
        "baseline"
    ]["statements_total"] == 10
    sql_catalog = profile["performance"]["measurements"]["sql-attribution"]["catalog"]
    assert sql_catalog["component"] == "cognition"
    assert profile["performance"]["catalog"][0]["collected"] is False
    assert profile["performance"]["suite"]["report_type"] == "performance-suite"


def test_offline_profile_rejects_duplicate_or_mismatched_performance_artifacts() -> None:
    report = _performance_report()
    with pytest.raises(ValueError, match="duplicate performance report"):
        compose_offline_profile(_quality_report(), [report, report])

    mismatched = {
        **report,
        "measurement": {
            **report["measurement"],
            "performance_component": "ai-runtime",
        },
    }
    with pytest.raises(ValueError, match="component mismatch"):
        compose_offline_profile(_quality_report(), [mismatched])

    bad_suite = {
        **_performance_suite(),
        "profile": {"quick": True, "selected_ids": ["prompt-assembly"]},
        "summary": {
            **_performance_suite()["summary"],
            "passed": 0,
        },
    }
    with pytest.raises(ValueError, match="summary mismatch"):
        compose_offline_profile(_quality_report(), performance_suite=bad_suite)

    bad_quality = {
        **_quality_report(),
        "selection": {"selected_ids": ["wrong"], "components": ["C1"]},
    }
    with pytest.raises(ValueError, match="selection ids"):
        compose_offline_profile(bad_quality)


@pytest.mark.parametrize(
    "bad_report",
    [
        {"schema_version": 2, "summary": {}, "by_component": {}, "evaluations": []},
        {"schema_version": 1, "summary": {}, "evaluations": []},
        {"schema_version": 1, "summary": {}, "by_component": {}, "evaluations": "bad"},
    ],
)
def test_offline_profile_rejects_invalid_quality_artifacts(
    bad_report: dict[str, object],
) -> None:
    with pytest.raises(ValueError):
        compose_offline_profile(bad_report)
