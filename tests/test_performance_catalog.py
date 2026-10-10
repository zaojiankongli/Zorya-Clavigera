from __future__ import annotations

import pytest

from sora.performance import (
    DEFAULT_PERFORMANCE_REGISTRY,
    DEFAULT_SQL_ATTRIBUTION_REGISTRY,
    PerformanceRegistry,
    PerformanceRunResult,
    PerformanceSpec,
    SqlAttributionComponentSpec,
    SqlAttributionRegistry,
    build_performance_metric_report,
    build_performance_run_report,
)


def test_default_performance_registry_is_complete_and_selectable() -> None:
    assert len(DEFAULT_PERFORMANCE_REGISTRY.specs) == 25
    assert DEFAULT_PERFORMANCE_REGISTRY.specs[0].id == "lint-scripts"
    assert DEFAULT_PERFORMANCE_REGISTRY.specs[-1].id == "session-stability"
    # ui.e2e.mjs sat in the tree for weeks asserting on a heading the shell no longer
    # rendered, and nothing noticed because nothing ran it. Every browser journey and
    # the Rust crate are members now, so the component list is pinned, not remembered.
    assert [spec.id for spec in DEFAULT_PERFORMANCE_REGISTRY.select(component="shell")] == [
        "shell-build",
        "shell-e2e",
        "shell-ui-e2e",
        "shell-cargo-test",
        "shell-appearance-e2e",
        "shell-life-project-e2e",
        "shell-model-failure-e2e",
        "shell-copresence-shared-e2e",
    ]
    # loop_lag.py used to be lint-only: nothing ran it, so the bulk-write failures
    # it hits stayed invisible for dozens of rounds.
    assert [spec.id for spec in DEFAULT_PERFORMANCE_REGISTRY.select(component="storage")] == [
        "db-growth",
        "loop-lag",
    ]
    assert DEFAULT_PERFORMANCE_REGISTRY.select(("loop-lag",))[0].gates is True
    assert DEFAULT_PERFORMANCE_REGISTRY.select(
        ("hotpath-plans", "sql-attribution")
    ) == (
        DEFAULT_PERFORMANCE_REGISTRY.select(("hotpath-plans",))[0],
        DEFAULT_PERFORMANCE_REGISTRY.select(("sql-attribution",))[0],
    )
    assert [spec.id for spec in DEFAULT_PERFORMANCE_REGISTRY.select(
        component="ai-runtime"
    )] == [
        "prompt-assembly",
        "turn-baseline",
        "first-token",
        "cancel-latency",
        "turn-cost",
        "startup",
        "session-stability",
    ]


def test_performance_registry_is_immutable_and_rejects_duplicate_selection() -> None:
    extra = PerformanceSpec(
        "test-extra",
        "test_extra.py",
        "test-only performance entry",
        "test",
        False,
        False,
    )
    extended = DEFAULT_PERFORMANCE_REGISTRY.register(extra)

    assert all(spec.id != extra.id for spec in DEFAULT_PERFORMANCE_REGISTRY.specs)
    assert extended.specs[-1] is extra
    with pytest.raises(ValueError, match="performance spec ids must be unique"):
        extended.select(("test-extra", "test-extra"))
    with pytest.raises(ValueError, match="unknown performance spec"):
        extended.select(("not-registered",))


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"id": "", "script": "x.py", "description": "x", "component": "x"}, "ids"),
        (
            {
                "id": "x",
                "script": "../x.py",
                "description": "x",
                "component": "x",
            },
            "escape",
        ),
        (
            {
                "id": "x",
                "script": "C:\\x.py",
                "description": "x",
                "component": "x",
            },
            "relative",
        ),
        (
            {"id": "x", "script": "x.py", "description": "", "component": "x"},
            "descriptions",
        ),
    ],
)
def test_performance_spec_rejects_invalid_metadata(
    kwargs: dict[str, str], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        PerformanceSpec(gates=False, long_running=False, **kwargs)


def test_performance_registry_rejects_duplicate_ids() -> None:
    spec = PerformanceSpec("duplicate", "a.py", "a", "test", False, False)
    with pytest.raises(ValueError, match="performance spec ids must be unique"):
        PerformanceRegistry.from_specs((spec, spec))


def test_sql_attribution_registry_prefers_specific_prefix_and_has_other_bucket() -> None:
    registry = SqlAttributionRegistry.from_components(
        (
            SqlAttributionComponentSpec("broad", ("sora.cognition",)),
            SqlAttributionComponentSpec("specific", ("sora.cognition.retrieval",)),
        )
    )

    assert registry.component_for("sora.cognition.retrieval") == "specific"
    assert registry.component_for("sora.cognition.store") == "broad"
    assert registry.component_for("sora.cognition.retrieval_extra") == "broad"
    assert registry.component_for("sora.runtime.runs") == "OTHER"
    assert DEFAULT_SQL_ATTRIBUTION_REGISTRY.component_for("sora.runtime.runs") == "M1"


def test_sql_attribution_registry_rejects_duplicate_prefixes() -> None:
    with pytest.raises(ValueError, match="module prefixes must be unique"):
        SqlAttributionRegistry.from_components(
            (
                SqlAttributionComponentSpec("one", ("sora.one",)),
                SqlAttributionComponentSpec("two", ("sora.one",)),
            )
        )


def test_performance_run_report_preserves_quick_skip_and_gate_summary() -> None:
    specs = DEFAULT_PERFORMANCE_REGISTRY.select(
        ("prompt-assembly", "first-token", "cancel-latency")
    )
    report = build_performance_run_report(
        specs,
        (
            PerformanceRunResult("prompt-assembly", "PASS", return_code=0),
            PerformanceRunResult("first-token", "SKIP", skip_reason="quick profile"),
            PerformanceRunResult("cancel-latency", "FAIL", return_code=1),
        ),
        quick=True,
    )

    assert report["report_type"] == "performance-suite"
    assert report["profile"] == {
        "quick": True,
        "selected_ids": ["prompt-assembly", "first-token", "cancel-latency"],
    }
    assert report["summary"] == {
        "selected": 3,
        "passed": 1,
        "failed": 1,
        "skipped": 1,
        "missing": 0,
        "gating_failures": 1,
    }
    assert report["gating_failures"] == ["cancel-latency"]


def test_performance_run_result_rejects_inconsistent_status_codes() -> None:
    with pytest.raises(ValueError, match="non-zero return code"):
        PerformanceRunResult("prompt-assembly", "FAIL", return_code=0)
    with pytest.raises(ValueError, match="return code 0"):
        PerformanceRunResult("prompt-assembly", "PASS", return_code=1)


def test_ai_runtime_metric_report_is_registered_and_composable() -> None:
    report = build_performance_metric_report(
        "first-token",
        {"cases": [{"id": "instant", "total_first_ms": 1.0}]},
    )

    assert report["report_type"] == "performance-metric"
    assert report["measurement"] == {
        "id": "first-token",
        "performance_component": "ai-runtime",
        "provider": "disabled",
        "basis": "offline-stand-in",
    }
    cognition_report = build_performance_metric_report("hotpath-ab", {})
    assert cognition_report["measurement"]["performance_component"] == "cognition"


def test_every_registered_member_carries_a_hard_deadline() -> None:
    """No gate may be able to run forever.

    ``perf_all.py`` used to call ``subprocess.run`` with no ``timeout``, so a single
    hanging check left the whole suite running -- and "still running" reads the same as
    "passed" to anything watching the gate. The deadline is catalog metadata (this
    module owns validated metadata; perf_all owns execution), so it is pinned here.
    """

    for spec in DEFAULT_PERFORMANCE_REGISTRY.specs:
        assert spec.timeout_s > 0, f"{spec.id} has no deadline"
        # 1800s is the ceiling: long enough for the slowest member today (session
        # stability, ~35s) with orders of margin, short enough that a wedged browser
        # cannot hold the gate for an hour.
        assert spec.timeout_s <= 1800, f"{spec.id} allows {spec.timeout_s}s"

    with pytest.raises(ValueError, match="positive"):
        PerformanceSpec(
            id="x",
            script="x.py",
            description="x",
            component="x",
            gates=False,
            long_running=False,
            timeout_s=0,
        )


def test_a_hanging_component_is_cut_off_and_reported_red(tmp_path) -> None:
    """The enforcement itself: a deadline expiry becomes a failure, not a hang."""

    import importlib.util
    import sys
    import time
    from pathlib import Path

    script = tmp_path / "hanger.py"
    script.write_text("import time\n\ntime.sleep(30)\n", encoding="utf-8")

    perf_all_path = Path(__file__).resolve().parents[1] / "core" / "scripts" / "perf_all.py"
    module_name = "_sora_perf_all_deadline_test"
    spec_def = importlib.util.spec_from_file_location(module_name, perf_all_path)
    assert spec_def is not None and spec_def.loader is not None
    module = importlib.util.module_from_spec(spec_def)
    sys.modules[module_name] = module
    spec_def.loader.exec_module(module)

    started = time.perf_counter()
    result = module.run_script(script, Path(sys.executable), tmp_path, 2)
    elapsed = time.perf_counter() - started

    assert result.timed_out is True, "a 30s sleeper must not finish inside a 2s deadline"
    assert result.returncode != 0, "a cut-off run cannot look like a pass"
    assert elapsed < 15, f"the deadline was not enforced, took {elapsed:.1f}s"
    assert isinstance(result.stdout, str) and isinstance(result.stderr, str)

    quick = module.run_script(
        tmp_path / "quick.py", Path(sys.executable), tmp_path, 30
    )
    assert quick.timed_out is False, "a missing script must not be reported as a timeout"
    assert quick.returncode != 0
