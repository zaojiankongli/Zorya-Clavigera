"""E10: the cross-day scenario runs, and shrinking it is visible.

ui.e2e.mjs sat in the tree for weeks asserting a heading the shell no longer
rendered, and nothing noticed because nothing ran it. The scenario script is
therefore run by pytest (subprocess, real exit code), and the PASS-count
floor keeps an assertion from being silently deleted: the scenario would
still exit 0 with one check removed, but the floor would go red.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from sora.subproc import run_bounded

ROOT = Path(__file__).resolve().parents[1]
SCENARIO = ROOT / "core" / "scripts" / "scenario_cross_day.py"
# Floor, not equality: the timeline grows when new cross-day semantics land.
# Lowering this number is a reviewable diff, not a silent edit.
MIN_STEPS = 14


@pytest.mark.asyncio
async def test_cross_day_scenario_passes_with_step_floor() -> None:
    assert SCENARIO.exists(), f"scenario script missing: {SCENARIO}"
    result = run_bounded(
        [
            str(ROOT / "core" / ".venv" / "Scripts" / "python.exe"),
            str(SCENARIO),
        ],
        cwd=ROOT / "core",
        timeout_s=300,
    )
    output = (result.stdout + result.stderr).strip()
    if result.timed_out:
        pytest.fail("cross-day scenario hit its deadline")
    assert result.returncode == 0, output
    assert "SCENARIO_CROSS_DAY_OK" in output, output
    steps = len(re.findall(r"^PASS ", output, flags=re.MULTILINE))
    assert steps >= MIN_STEPS, (
        f"scenario shrank to {steps} PASS steps (floor {MIN_STEPS}); "
        "if checks were removed on purpose, update the floor in the same diff"
    )
    # A gutted check still prints PASS, so the floor alone cannot see it:
    # spot-check that the load-bearing readings are actually reported.
    for needle in (
        "修正成为当前事实",
        "重读不自动强化情绪",
        "遗忘只牵连同源事实",
        "边界仍然在场",
    ):
        assert needle in output, f"a load-bearing check lost its reading: {needle}"
