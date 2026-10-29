from __future__ import annotations

from datetime import date

import pytest

from sora.performance import DEFAULT_PERFORMANCE_REGISTRY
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
        "schema_version": 3,
        "report_type": "performance-suite",
        "profile": {"quick": True, "selected_ids": ["prompt-assembly"]},
        "summary": {
            "selected": 1,
            "passed": 1,
            "failed": 0,
            "skipped": 0,
            "missing": 0,
            "gating_failures": 0,
            "stale_artifacts": 0,
        },
        "gating_failures": [],
        "stale_artifacts": [],
        "results": [
            {
                "id": "prompt-assembly",
                "script": "prompt_assembly.py",
                "component": "ai-runtime",
                "gates": False,
                "long_running": False,
                "status": "PASS",
                "stale": False,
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

def test_a_performance_suite_carrying_a_known_failure_is_readable() -> None:
    """P-333: the consumer used to REJECT every report that carried a known failure.

    Measured 2026-10-28: `_validate_performance_suite` recomputed `gating_failures` as
    "FAIL and gates", while the producer (P-307) excludes known failures from that list
    on purpose. So `compose_offline_report.py --performance-suite <a quick run>` raised
    `performance suite gating_failures mismatch` for every run -- a quick run always
    contains `privacy-restore-drill`, which is red by design.

    The report below is built by the real producer, so this pins the two sides together
    rather than restating the shape by hand.
    """

    from sora.performance import (
        DEFAULT_PERFORMANCE_REGISTRY,
        PerformanceRunResult,
        build_performance_run_report,
    )

    specs = DEFAULT_PERFORMANCE_REGISTRY.select(("privacy-restore-drill",))
    suite = build_performance_run_report(
        specs,
        (PerformanceRunResult("privacy-restore-drill", "FAIL", return_code=1),),
        quick=False,
        today=date(2026, 10, 28),
    )
    assert suite["gating_failures"] == []

    from sora.reporting import _validate_performance_suite

    _validate_performance_suite(suite, DEFAULT_PERFORMANCE_REGISTRY)


def test_a_performance_suite_must_declare_the_current_contract() -> None:
    """P-333: `schema_version` 3, because 1.x changed meaning without saying so."""

    from sora.reporting import _validate_performance_suite

    stale = _performance_suite()
    stale["schema_version"] = 1
    with pytest.raises(ValueError, match="schema_version must be 3"):
        _validate_performance_suite(stale, DEFAULT_PERFORMANCE_REGISTRY)


def test_a_known_failure_row_must_match_the_catalog() -> None:
    """The verdict is the report's, but the contract text is the catalog's."""

    from sora.reporting import _validate_performance_suite

    tampered = _performance_suite()
    row = tampered["results"][0]
    row["known_failure"] = "something the catalog does not say"
    with pytest.raises(ValueError, match="known_failure mismatch"):
        _validate_performance_suite(tampered, DEFAULT_PERFORMANCE_REGISTRY)

def test_a_stale_verdict_reaches_the_machine_readable_report() -> None:
    """P-354: "passed, but against an older artifact" must survive into the JSON.

    Measured 2026-10-29 on a real report: `perf_all` printed
    `STALE ARTIFACTS: shell-packaged-journey` and its marker carried the count, while the
    suite JSON showed that member as a clean `PASS` with no field mentioning staleness.
    Anything reading the report (the composed offline profile, trend tooling, CI) could
    not tell a verdict measured on the current source from one measured on a 37-hour-old
    build -- which is exactly the gap P-308 closed for known failures in the same file.
    """

    from datetime import date

    from sora.performance import (
        DEFAULT_PERFORMANCE_REGISTRY,
        PerformanceRunResult,
        build_performance_run_report,
    )

    specs = DEFAULT_PERFORMANCE_REGISTRY.select(("cancel-latency",))
    report = build_performance_run_report(
        specs,
        (
            PerformanceRunResult(
                "cancel-latency", "PASS", return_code=0, stale=True
            ),
        ),
        quick=False,
        today=date(2026, 10, 29),
    )

    row = report["results"][0]
    assert row["stale"] is True
    assert report["stale_artifacts"] == ["cancel-latency"]
    assert report["summary"]["stale_artifacts"] == 1

    from sora.reporting import _validate_performance_suite

    _validate_performance_suite(report, DEFAULT_PERFORMANCE_REGISTRY)


def test_a_report_must_say_whether_each_verdict_was_current() -> None:
    """P-354: the field is required, so a reader cannot infer a missing answer as "yes"."""

    from sora.reporting import _validate_performance_suite

    tampered = _performance_suite()
    del tampered["results"][0]["stale"]
    with pytest.raises(ValueError, match="stale must be a boolean"):
        _validate_performance_suite(tampered, DEFAULT_PERFORMANCE_REGISTRY)


def test_a_stale_flag_cannot_be_attached_to_a_failure() -> None:
    from sora.performance import PerformanceRunResult

    with pytest.raises(ValueError, match="only a passing result can be stale"):
        PerformanceRunResult("x", "FAIL", return_code=1, stale=True)
