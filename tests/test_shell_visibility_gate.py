"""The real-launch visibility probe must stay a gate member and stay binary.

WHY THIS EXISTS
---------------
P-01's premise: the shell once started with **no window at all** while every unit test
and browser journey stayed green, because none of them launches the real binary and
looks for a top-level window. `core/scripts/verify_shell_visibility.py` is the only
check that does, and until 2026-10-19 **nothing referenced it** -- a verifier nobody
runs equals no verification.

This test pins the three properties that make it usable as a member:

1. **It skips honestly** when a prerequisite is absent (no debug binary, no venv, no
   staged data root, non-Windows). A gate member that goes red because a developer did
   not run `cargo build` would be noise, and a member that pretends it verified
   something is worse.
2. **Its verdict is binary, not a count.** Measured window-visible streaks swing
   29-36 out of 40 on this machine; the gate is "window became visible > 0 samples and
   the native failure dialog appeared 0 times". A threshold here would flake.
3. **It is a registered perf_all member** and is `long_running` (it launches the real
   GUI), so `--quick` stays headless while the full gate covers it.

The behavioural half is the probe run itself; this file keeps it from being trimmed.
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "core" / "scripts" / "verify_shell_visibility.py"


def test_the_probe_skips_honestly_when_a_prerequisite_is_absent() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    skipped = source.count("SHELL_VISIBILITY_SKIPPED")
    assert skipped >= 4, (
        "the probe must name a skip for every prerequisite (non-Windows, missing "
        f"binary, missing venv, missing staged data root); found {skipped}"
    )
    for needle in ("no debug binary", "no core venv", "could not prepare a data root"):
        assert needle in source, f"missing honest skip for: {needle}"
    assert "_prepare_data_root" in source and "apply_migrations" in source, (
        "the probe must build its own data root; requiring a hand-staged copy under "
        "output/appdata made the only real-launch check SKIP on every clean machine"
    )
    assert 'output" / "appdata' not in source, (
        "the probe must not depend on the local staged copy again"
    )


def test_the_verdict_is_binary_not_a_visible_streak_threshold() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert "visible = best > 0" in source, (
        "the verdict must be 'the window became visible at all', not a threshold"
    )
    assert "dialogs = dialog_samples == 0" in source, (
        "the native failure dialog (#32770) must be an absolute prohibition"
    )
    assert "best >=" not in source, (
        "a visible-sample threshold is known to flake (29-36 of 40 measured); keep the "
        "binary shape and report the streak as a reading"
    )
    assert "SHELL_VISIBILITY_OK" in source and "SHELL_VISIBILITY_FAILED" in source


def test_the_probe_is_a_long_running_gate_member() -> None:
    from sora.performance import DEFAULT_PERFORMANCE_REGISTRY

    spec = next(s for s in DEFAULT_PERFORMANCE_REGISTRY.specs if s.id == "shell-visibility")
    assert spec.script == "verify_shell_visibility.py"
    assert spec.gates is True, "a measurement nobody gates on cannot protect P-01"
    assert spec.long_running is True, (
        "the probe launches the real GUI; --quick must stay headless and the full run "
        "must cover it"
    )
    assert spec.timeout_s > 0
