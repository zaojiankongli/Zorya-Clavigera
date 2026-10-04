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
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from sora.performance import (
    DEFAULT_PERFORMANCE_REGISTRY,
    PerformanceRunResult,
    build_performance_run_report,
)

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    PY = Path(sys.executable)

PERFORMANCE_SPECS = DEFAULT_PERFORMANCE_REGISTRY.specs


def _pin_scratch_root() -> Path | None:
    """Give the measurements a scratch directory that accepts file creation.

    CPython chooses a temp dir by creating a file in each candidate. When every
    candidate refuses - a sandboxed child process on this machine may create
    directories inside %TEMP% but not files there - it falls back to os.curdir, so
    every measurement's temporary database lands in the repository, and SQLite's
    own spill file for a bulk write fails with SQLITE_CANTOPEN. A directory created
    here under the original temp root does accept file creation, and the spawned
    scripts inherit the redirect. Returns None when nothing had to change.
    """
    repo = ROOT.parent
    current = Path(tempfile.gettempdir()).resolve()
    if current != repo and repo not in current.parents:
        return None
    base = Path(
        os.environ.get("TEMP")
        or os.environ.get("TMP")
        or str(Path(tempfile.gettempdir()).anchor)
    )
    root = base / "sora-perf-scratch"
    root.mkdir(parents=True, exist_ok=True)
    probe = root / "probe"
    probe.write_bytes(b"")
    probe.unlink()
    os.environ["TEMP"] = str(root)
    os.environ["TMP"] = str(root)
    os.environ["TMPDIR"] = str(root)
    tempfile.tempdir = str(root)
    return root


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="skip the long scenarios")
    parser.add_argument(
        "--only",
        action="append",
        choices=[spec.id for spec in PERFORMANCE_SPECS],
        help="run only this registered measurement (may be repeated)",
    )
    parser.add_argument(
        "--component",
        choices=DEFAULT_PERFORMANCE_REGISTRY.components,
        help="run only measurements in this registered component",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        help="optional machine-readable performance suite report destination",
    )
    args = parser.parse_args()

    try:
        selected_specs = DEFAULT_PERFORMANCE_REGISTRY.select(
            tuple(args.only) if args.only else None,
            component=args.component,
        )
    except ValueError as exc:
        parser.error(str(exc))
    if not selected_specs:
        parser.error("the selected performance profile contains no measurements")

    pinned_scratch = _pin_scratch_root()
    if pinned_scratch is not None:
        print(f"scratch root redirected out of the worktree: {pinned_scratch}", flush=True)

    failures: list[str] = []
    skipped: list[str] = []
    run_results: list[PerformanceRunResult] = []
    started_all = time.perf_counter()

    for spec in selected_specs:
        path = ROOT / "scripts" / spec.script
        if not path.exists():
            failures.append(f"{spec.id} (missing)")
            run_results.append(PerformanceRunResult(spec.id, "MISSING"))
            print(f"[MISSING] {spec.script}", flush=True)
            continue
        if args.quick and spec.long_running:
            skipped.append(spec.id)
            run_results.append(
                PerformanceRunResult(spec.id, "SKIP", skip_reason="quick profile")
            )
            print(f"[ SKIP ] {spec.script:<24} {spec.description}", flush=True)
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
        run_results.append(
            PerformanceRunResult(
                spec.id,
                "PASS" if ok else "FAIL",
                return_code=proc.returncode,
            )
        )
        status = "  ok  " if ok else " FAIL "
        print(f"[{status}] {spec.script:<24} {spec.description}  ({elapsed:.1f}s)", flush=True)
        if not ok:
            # A failing measurement is reported; only asserting checks gate.
            print(f"         exit={proc.returncode}")
            tail = (proc.stdout or "").strip().splitlines()[-6:]
            for line in tail:
                print(f"         | {line}")
            if spec.gates:
                failures.append(spec.id)
            else:
                print("         (measurement, does not gate)")

    total = time.perf_counter() - started_all
    report = build_performance_run_report(
        selected_specs,
        run_results,
        quick=args.quick,
    )
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"JSON {args.json_out.resolve()}", flush=True)
    print()
    print(f"ran {len(selected_specs) - len(skipped)} step(s) in {total:.1f}s")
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
