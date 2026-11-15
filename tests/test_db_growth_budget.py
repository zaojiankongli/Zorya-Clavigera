"""`db_growth` must be able to FAIL, not only report.

Measured 2026-10-18: `db_growth.py` had zero assertions. It printed
rows/turn, bytes/turn and a one-year projection, then always exited 0. So a
ten-fold growth regression would have printed a bigger number and the gate would
have stayed green -- the member proved it *ran*, never that the reading was sane.

That is the same "green but unable to fail" shape this session keeps finding, and
it matters more here than for the timing members: AGENTS.md forbids absolute
millisecond assertions (they flake), which is why `first_token` / `cancel_latency`
/ `turn_cost` legitimately only report. Growth is measured in BYTES, which is a
property of the code and the schema, not of the machine's speed.

The measurement is deterministic: two consecutive runs report the same
bytes/turn, so a budget can be asserted without flaking. The NUMBER itself is a
property of the code and moves when the prompt gains a context item (measured
25231 -> 25313 bytes/turn when the stage-address line landed; one more selected
item is persisted with the retrieval trace). That is why the over-budget arm
asserts the reported number is NAMED, not what it equals.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[1] / "core"
SCRIPT = CORE / "scripts" / "db_growth.py"
PY = CORE / ".venv" / "Scripts" / "python.exe"
if not PY.exists():  # pragma: no cover - only when the venv is missing
    PY = Path(sys.executable)

#: The last measured value, for the failure message only. The budget is set with
#: headroom (1024 MiB vs ~440.6 MiB today = 2.3x), deliberately loose because a
#: bound tuned to today's reading fails on the next real feature -- and it did:
#: adding one context item moved this number by ~1.5 MiB/year.
MEASURED_ANNUAL_MIB = 440.6


def _run(*args: str, json_out: Path | None = None) -> subprocess.CompletedProcess:
    cmd = [str(PY), "scripts/db_growth.py", *args]
    if json_out is not None:
        cmd += ["--json-out", str(json_out)]
    return subprocess.run(
        cmd,
        cwd=CORE,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        timeout=900,
    )


def test_the_default_budget_passes_and_says_so() -> None:
    """The member is green today, and the green is a *judged* green."""
    result = _run()
    assert result.returncode == 0, result.stdout[-800:] + result.stderr[-400:]
    assert "annual projection within budget" in result.stdout, result.stdout[-600:]
    assert "DB_GROWTH_OK" in result.stdout


def test_a_tighter_budget_fails_the_member(tmp_path: Path) -> None:
    """The load-bearing arm: the member CAN fail.

    Without this, the assertion is decoration -- and the defect it replaces
    (always exit 0) would be indistinguishable from the fix.
    """
    result = _run("--max-annual-mib", "100")
    assert result.returncode == 1, (
        f"a 100 MiB budget must fail against a {MEASURED_ANNUAL_MIB} MiB reading;"
        f" exit was {result.returncode}\n{result.stdout[-800:]}"
    )
    assert "DB_GROWTH_OVER_BUDGET" in result.stdout, result.stdout[-600:]
    # The message must NAME the numbers, or a reader cannot tell how far over.
    # It must not pin today's exact reading: a legitimate new prompt item moves
    # the byte count (that is a property of the code, not a regression).
    import re

    assert re.search(r"projected \d+\.\d+ MiB/year", result.stdout), result.stdout[-600:]
    assert re.search(r"measured \d+ bytes/turn", result.stdout), result.stdout[-600:]
    assert "100 MiB budget" in result.stdout, result.stdout[-600:]


def test_a_loose_budget_passes_so_the_failure_is_about_the_number() -> None:
    """Negative control: the member is not simply broken under a flag."""
    result = _run("--max-annual-mib", "100000")
    assert result.returncode == 0, result.stdout[-800:] + result.stderr[-400:]
    assert "DB_GROWTH_OK" in result.stdout


def test_the_report_carries_the_budget_it_was_judged_against(tmp_path: Path) -> None:
    """The JSON must record the budget, not only the projections.

    A report that stores `projections_mib` but not the bound leaves the next
    reader unable to tell whether the numbers were checked or merely printed.
    """
    out = tmp_path / "growth.json"
    result = _run("--max-annual-mib", "2048", json_out=out)
    assert result.returncode == 0, result.stdout[-800:]

    payload = json.loads(out.read_text(encoding="utf-8"))
    metrics = payload.get("metrics") or payload
    assert "projections_mib" in metrics, list(metrics)
    assert metrics.get("annual_budget_mib") == 2048, metrics.get("annual_budget_mib")
    # The projected value and the budget are the same numbers the check used.
    annual = metrics["projections_mib"]["50 turns/day x 1 year"]
    assert annual < metrics["annual_budget_mib"]
