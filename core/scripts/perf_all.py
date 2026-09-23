"""Run every performance measurement this pass produced, in one command.

Run: uv run --project core --directory core python scripts/perf_all.py
     uv run --project core --directory core python scripts/perf_all.py --quick

Fourteen rounds of work left ten measurement scripts behind. Running them one at a
time is error-prone and easy to skip, so this drives all of them and prints a
single summary. None of them contacts a Provider; all of them use temporary data
directories.

The shell checks (build, browser e2e, frozen smoke) are here because two of them were
written and then left unrun for dozens of rounds - and both turned out to be broken when
finally executed. Anything that is only checked "later" does not get checked.

Two kinds of result are reported, and the distinction matters:

* checks with a pass/fail condition (query plans, stability, cancellation silence)
  affect the exit code;
* measurements without a threshold (timings, growth) are printed for the record but
  never fail the run, because a wall-clock threshold on a shared desktop is a flaky
  test rather than a guard.

--quick skips the long scenarios (session stability, 400 turns) and is meant for a
pre-commit sanity check.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    PY = Path(sys.executable)

# (script, description, affects exit code, skipped by --quick)
STEPS: tuple[tuple[str, str, bool, bool], ...] = (
    ("lint_scripts.py", "core/scripts passes the same ruff config as src", True, False),
    ("doc_claims.py", "handoff document matches the code", True, False),
    ("watchdog_check.py", "the test watchdog fires and names the hung test", True, False),
    ("protocol_drift.py", "checked-in protocol matches its source", True, False),
    ("shell_build.py", "the shell still compiles", True, True),
    ("e2e_memory.py", "the shell drives a real Core end to end", True, True),
    ("frozen_smoke.py", "the frozen Core starts and serves", True, True),
    ("explain_hotpaths.py", "query plans use the hot-path indexes", True, False),
    ("perf_hotpath_ab.py", "before/after A/B for the polish points", False, False),
    ("prompt_assembly.py", "prompt assembly stays serial", False, False),
    ("perf_baseline.py", "per-turn statement counts", False, True),
    ("first_token.py", "first-token latency breakdown", False, True),
    ("cancel_latency.py", "cancel latency and post-cancel silence", True, True),
    ("turn_cost.py", "local work vs provider wait", False, True),
    ("db_growth.py", "rows and bytes added per turn", False, True),
    ("startup_time.py", "process launch to SORA_CORE_READY", False, True),
    ("session_stability.py", "400-turn memory and state stability", True, True),
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="skip the long scenarios")
    args = parser.parse_args()

    failures: list[str] = []
    skipped: list[str] = []
    started_all = time.perf_counter()

    for script, description, gates, long_running in STEPS:
        path = ROOT / "scripts" / script
        if not path.exists():
            failures.append(f"{script} (missing)")
            print(f"[MISSING] {script}", flush=True)
            continue
        if args.quick and long_running:
            skipped.append(script)
            print(f"[ SKIP ] {script:<24} {description}", flush=True)
            continue

        started = time.perf_counter()
        proc = subprocess.run(
            [str(PY), str(path)],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        elapsed = time.perf_counter() - started
        ok = proc.returncode == 0
        status = "  ok  " if ok else " FAIL "
        print(f"[{status}] {script:<24} {description}  ({elapsed:.1f}s)", flush=True)
        if not ok:
            # A failing measurement is reported; only asserting checks gate.
            print(f"         exit={proc.returncode}")
            tail = (proc.stdout or "").strip().splitlines()[-6:]
            for line in tail:
                print(f"         | {line}")
            if gates:
                failures.append(script)
            else:
                print("         (measurement, does not gate)")

    total = time.perf_counter() - started_all
    print()
    print(f"ran {len(STEPS) - len(skipped)} step(s) in {total:.1f}s")
    if skipped:
        print(f"skipped by --quick: {', '.join(skipped)}")
    if failures:
        print(f"GATING FAILURES: {', '.join(failures)}")
        print("PERF_ALL_FAILED")
        return 1
    print("PERF_ALL_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())