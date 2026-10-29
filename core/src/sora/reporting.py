"""Composable local quality/performance report assembly.

Quality evaluation and performance measurement deliberately keep different
component taxonomies. This module combines their artifacts without pretending
that a C1 quality score and an AI-runtime SQL count are the same metric.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from sora.performance import DEFAULT_PERFORMANCE_REGISTRY, PerformanceRegistry
from sora.quality_diagnostics import project_quality_diagnostics


def compose_offline_profile(
    quality_report: Mapping[str, Any],
    performance_reports: Sequence[Mapping[str, Any]] = (),
    *,
    performance_suite: Mapping[str, Any] | None = None,
    performance_registry: PerformanceRegistry = DEFAULT_PERFORMANCE_REGISTRY,
) -> dict[str, Any]:
    """Compose validated local quality and performance artifacts.

    The resulting profile keeps quality components (C0-C5/M3) separate from
    performance measurement components (cognition/ai-runtime/etc.). Collected
    measurements are attached to the static performance catalog; uncollected
    catalog entries remain explicit instead of disappearing from the report.
    """

    _validate_quality_report(quality_report)
    quality_metrics = _quality_metric_artifacts(quality_report)
    quality_projection = {
        "schema_version": quality_report["schema_version"],
        "metrics": quality_metrics,
    }
    if performance_suite is not None:
        _validate_performance_suite(performance_suite, performance_registry)
    reports_by_id: dict[str, Mapping[str, Any]] = {}
    for report in performance_reports:
        measurement = report.get("measurement")
        if not isinstance(measurement, Mapping):
            raise ValueError("performance report must contain measurement metadata")
        report_id = measurement.get("id")
        if not isinstance(report_id, str) or not report_id.strip():
            raise ValueError("performance report measurement id must be non-empty")
        if report_id in reports_by_id:
            raise ValueError(f"duplicate performance report: {report_id}")
        spec = performance_registry.select((report_id,))
        declared_component = measurement.get("performance_component")
        if declared_component != spec[0].component:
            raise ValueError(
                f"performance report component mismatch for {report_id}: "
                f"{declared_component!r} != {spec[0].component!r}"
            )
        reports_by_id[report_id] = report

    catalog = [
        {
            "id": spec.id,
            "description": spec.description,
            "component": spec.component,
            "gates": spec.gates,
            "long_running": spec.long_running,
            "collected": spec.id in reports_by_id,
        }
        for spec in performance_registry.specs
    ]
    measurements = {
        report_id: {
            "catalog": next(item for item in catalog if item["id"] == report_id),
            "report": report,
        }
        for report_id, report in reports_by_id.items()
    }
    return {
        "schema_version": 1,
        "profile": "offline-v1",
        "quality": {
            "schema_version": quality_report["schema_version"],
            "application_version": quality_report.get("application_version"),
            "git_revision": quality_report.get("git_revision"),
            "generated_at": quality_report.get("generated_at"),
            "selection": quality_report.get("selection"),
            "summary": quality_report["summary"],
            "by_component": quality_report["by_component"],
            "evaluations": quality_report["evaluations"],
            "metrics": quality_metrics,
            "diagnostics": project_quality_diagnostics(
                {"quality": quality_projection}
            ),
        },
        "performance": {
            "catalog": catalog,
            "suite": performance_suite,
            "measurements": measurements,
        },
    }


def _validate_quality_report(report: Mapping[str, Any]) -> None:
    if report.get("schema_version") != 1:
        raise ValueError("quality report schema_version must be 1")
    for key in ("summary", "by_component", "evaluations"):
        if key not in report:
            raise ValueError(f"quality report missing {key}")
    if not isinstance(report["summary"], Mapping):
        raise ValueError("quality report summary must be an object")
    if not isinstance(report["by_component"], Mapping):
        raise ValueError("quality report by_component must be an object")
    if not isinstance(report["evaluations"], Sequence) or isinstance(
        report["evaluations"], (str, bytes)
    ):
        raise ValueError("quality report evaluations must be an array")
    for evaluation in report["evaluations"]:
        if not isinstance(evaluation, Mapping):
            raise ValueError("quality report evaluations must contain objects")
        evaluation_id = evaluation.get("id")
        if not isinstance(evaluation_id, str) or not evaluation_id.strip():
            raise ValueError("quality evaluation ids must be non-empty")
        metrics = evaluation.get("metrics")
        if metrics is not None and not isinstance(metrics, Mapping):
            raise ValueError(f"quality evaluation metrics must be an object: {evaluation_id}")
    selection = report.get("selection")
    if selection is not None:
        if not isinstance(selection, Mapping):
            raise ValueError("quality report selection must be an object")
        selected_ids = selection.get("selected_ids")
        components = selection.get("components")
        evaluations = report["evaluations"]
        evaluation_ids = [
            item.get("id")
            for item in evaluations
            if isinstance(item, Mapping)
        ]
        evaluation_components = list(
            dict.fromkeys(
                item.get("component")
                for item in evaluations
                if isinstance(item, Mapping) and item.get("component") is not None
            )
        )
        if (
            not isinstance(selected_ids, Sequence)
            or isinstance(selected_ids, (str, bytes))
            or list(selected_ids) != evaluation_ids
        ):
            raise ValueError("quality report selection ids do not match evaluations")
        if (
            not isinstance(components, Sequence)
            or isinstance(components, (str, bytes))
            or list(components) != evaluation_components
        ):
            raise ValueError("quality report selection components do not match evaluations")


def _quality_metric_artifacts(
    report: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    """Project metric-bearing evaluations without hard-coding C1/C2 names."""

    artifacts: dict[str, dict[str, Any]] = {}
    for evaluation in report["evaluations"]:
        if not isinstance(evaluation, Mapping):
            continue
        metrics = evaluation.get("metrics")
        if metrics is None:
            continue
        evaluation_id = str(evaluation["id"])
        if evaluation_id in artifacts:
            raise ValueError(f"duplicate quality metric artifact: {evaluation_id}")
        artifacts[evaluation_id] = {
            "component": evaluation.get("component"),
            "status": evaluation.get("status"),
            "version": evaluation.get("version"),
            "diagnostic_metrics": evaluation.get("diagnostic_metrics", []),
            "metrics": metrics,
        }
    return artifacts


def _validate_performance_suite(
    report: Mapping[str, Any],
    registry: PerformanceRegistry,
) -> None:
    # P-333: bumped from 1. The 1.x reports gained `known_failure`, then
    # `known_failure_until` / `known_failure_expired` / `expired_known_failures`, and
    # P-307 changed what `gating_failures` MEANS (known failures are excluded) without
    # a version bump -- which is exactly how this validator drifted from the producer.
    # A reader can now tell which contract it is holding.
    if report.get("schema_version") != 3:
        raise ValueError("performance suite schema_version must be 3")
    if report.get("report_type") != "performance-suite":
        raise ValueError("performance report is not a performance suite")
    profile = report.get("profile")
    results = report.get("results")
    summary = report.get("summary")
    if not isinstance(profile, Mapping) or not isinstance(results, Sequence):
        raise ValueError("performance suite profile/results are invalid")
    if isinstance(results, (str, bytes)) or not isinstance(summary, Mapping):
        raise ValueError("performance suite summary/results are invalid")
    selected_ids = profile.get("selected_ids")
    if not isinstance(selected_ids, Sequence) or isinstance(selected_ids, (str, bytes)):
        raise ValueError("performance suite selected_ids must be an array")
    result_ids: list[str] = []
    for row in results:
        if not isinstance(row, Mapping):
            raise ValueError("performance suite results must be objects")
        result_id = row.get("id")
        if not isinstance(result_id, str) or not result_id.strip():
            raise ValueError("performance suite result id must be non-empty")
        if result_id in result_ids:
            raise ValueError(f"duplicate performance suite result: {result_id}")
        result_ids.append(result_id)
        spec = registry.select((result_id,))[0]
        if (
            row.get("component") != spec.component
            or row.get("script") != spec.script
            or row.get("gates") != spec.gates
            or row.get("long_running") != spec.long_running
        ):
            raise ValueError(f"performance suite catalog mismatch: {result_id}")
        if row.get("status") not in {"PASS", "FAIL", "SKIP", "MISSING"}:
            raise ValueError(f"invalid performance suite status: {result_id}")
        # P-333: the known-failure contract is a catalog fact, so it is checked here
        # like the other catalog facts. The VERDICT (active or expired) is the
        # report's, because it depends on the day the run happened -- a validator that
        # recomputed it from today's date would reject a report built yesterday across
        # a contract boundary.
        catalog_until = (
            spec.known_failure_until.isoformat()
            if spec.known_failure_until is not None
            else None
        )
        if row.get("known_failure") != spec.known_failure:
            raise ValueError(f"performance suite known_failure mismatch: {result_id}")
        if row.get("known_failure_until") != catalog_until:
            raise ValueError(
                f"performance suite known_failure_until mismatch: {result_id}"
            )
        if row.get("known_failure_active") and row["status"] != "FAIL":
            raise ValueError(
                f"a known failure must be a failing row: {result_id}"
            )
        # P-354: a stale verdict is a PASS measured on an older artifact. It must be
        # stated, and it cannot be attached to a failure (the marker is only read from
        # a member that exited 0).
        stale = row.get("stale")
        if not isinstance(stale, bool):
            raise ValueError(f"performance suite stale must be a boolean: {result_id}")
        if stale and row["status"] != "PASS":
            raise ValueError(f"only a passing row can be stale: {result_id}")
    if list(selected_ids) != result_ids:
        raise ValueError("performance suite selected_ids do not match results")
    expected_summary = {
        "selected": len(results),
        "passed": sum(row["status"] == "PASS" for row in results),
        "failed": sum(row["status"] == "FAIL" for row in results),
        "skipped": sum(row["status"] == "SKIP" for row in results),
        "missing": sum(row["status"] == "MISSING" for row in results),
    }
    for field, value in expected_summary.items():
        if summary.get(field) != value:
            raise ValueError(f"performance suite summary mismatch: {field}")
    gating_failures = report.get("gating_failures")
    # P-333: a KNOWN failure is red but not a gating failure -- that is the whole
    # point of the mechanism (P-307). This list used to be recomputed as "FAIL and
    # gates", so every report carrying a known failure was REJECTED here and
    # `compose_offline_report.py --performance-suite` could not read a quick run at
    # all (measured 2026-10-28). The row's own verdict decides, and the catalog
    # fields are cross-checked above.
    expected_gating_failures = [
        row["id"]
        for row in results
        if row["status"] == "MISSING"
        or (
            row["status"] == "FAIL"
            and row["gates"]
            and not row.get("known_failure_active")
        )
    ]
    if gating_failures != expected_gating_failures:
        raise ValueError("performance suite gating_failures mismatch")
    if summary.get("gating_failures") != len(expected_gating_failures):
        raise ValueError("performance suite gating failure count mismatch")
    expected_stale = [row["id"] for row in results if row.get("stale")]
    if report.get("stale_artifacts") != expected_stale:
        raise ValueError("performance suite stale_artifacts mismatch")
    if summary.get("stale_artifacts") != len(expected_stale):
        raise ValueError("performance suite stale count mismatch")
