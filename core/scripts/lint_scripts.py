"""Lint repository scripts with the same ruff config as src and tests.

Run: uv run --project core --directory core python scripts/lint_scripts.py

The documented lint command omitted script directories, so the core measurement scripts and
repository-level evaluation scripts were unchecked - and 16 violations had
accumulated, including ruff B023: a function defined inside a loop that reads loop
variables from the enclosing scope. That one is not cosmetic. loop_lag.py's
reset_active() is called after the loop body has moved on, so a closure that resolved
lineage at call time would silently reset the wrong instance and the measurement would
report "an early refusal" as the migration cost.

This is wired into perf_all.py so the gap cannot silently reopen: the lint scope is now
a checked claim rather than a convention someone has to remember.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCOPES = ("scripts", "../scripts", "src", "../tests")


def main() -> int:
    proc = subprocess.run(
        ["ruff", "check", *SCOPES, "--output-format", "concise"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=True,
    )
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    for line in output.splitlines():
        print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:180])
    if proc.returncode == 0:
        print(f"ruff clean across {' '.join(SCOPES)}")
        print("LINT_SCRIPTS_OK")
        return 0
    print(f"ruff failed with exit {proc.returncode}")
    print("LINT_SCRIPTS_FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
