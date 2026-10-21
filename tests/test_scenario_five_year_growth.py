"""P-94: the five-year growth scenario runs, and its verdict is not vacuous.

The cross-day scenario has a smoke test because ui.e2e.mjs sat in the tree for weeks
asserting a heading the shell no longer rendered, and nothing noticed because nothing
ran it. The same applies here: a growth scenario that quietly stops running puts
retention-capacity-v1 §15 ("五年模拟不会产生指数级 reflection/link 增长") back into the
state it was in before this slice -- "没有一件能验" -- without any test going red.

The timeline here is deliberately tiny. The full five-year run is a measurement, not a
unit test, but it drives the SAME script path: the same stores, the same rule-table
extraction, the same induction, the same retention run. A timeline that used a
different path would not be a smoke test of this script at all.

Two floors keep the test from being decorative:

- MIN_STEPS: a gutted script still exits 0 and still prints its marker, so the count
  of PASS lines is what notices a removed check.
- the reading assertions: the marker alone says "the shape held", not WHICH shape was
  measured, so the numbers that carry the meaning are required by name.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from sora.subproc import run_bounded

ROOT = Path(__file__).resolve().parents[1]
SCENARIO = ROOT / "core" / "scripts" / "scenario_five_year_growth.py"
# Floor, not equality: the vocabulary self-check grows when the pools grow.
MIN_STEPS = 40
# The tiny timeline: long enough for the vocabulary to form (so the measured epochs
# compare like with like), short enough for the suite.
TINY = ["--days", "60", "--warmup-days", "20", "--events-per-day", "4"]


@pytest.mark.asyncio
async def test_five_year_growth_scenario_passes_with_step_floor() -> None:
    assert SCENARIO.exists(), f"scenario script missing: {SCENARIO}"
    result = run_bounded(
        [
            str(ROOT / "core" / ".venv" / "Scripts" / "python.exe"),
            str(SCENARIO),
            *TINY,
        ],
        cwd=ROOT / "core",
        timeout_s=300,
    )
    output = (result.stdout + result.stderr).strip()
    if result.timed_out:
        pytest.fail("five-year growth scenario hit its deadline")
    assert result.returncode == 0, output
    assert "FIVE_YEAR_GROWTH_OK" in output, output
    steps = len(re.findall(r"^PASS ", output, flags=re.MULTILINE))
    assert steps >= MIN_STEPS, (
        f"scenario shrank to {steps} PASS steps (floor {MIN_STEPS}); if checks were "
        "removed on purpose, update the floor in the same diff"
    )
    # A gutted check still prints PASS, so the floor alone cannot see it: spot-check
    # that the load-bearing readings are actually reported.
    for needle in (
        "每事件派生行数",
        "全库行数",
        "墙钟",
        "词表与规则表对齐",
        "末 epoch 的每事件派生行数没有比首 epoch 抬升",
    ):
        assert needle in output, f"a load-bearing reading lost its report: {needle}"
