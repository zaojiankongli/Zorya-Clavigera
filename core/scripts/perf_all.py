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
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from sora.performance import (
    DEFAULT_PERFORMANCE_REGISTRY,
    PerformanceRunResult,
    build_performance_run_report,
)

ROOT = Path(__file__).resolve().parents[1]
from sora.scratch import pin_scratch_root  # noqa: E402

PY = ROOT / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    PY = Path(sys.executable)

PERFORMANCE_SPECS = DEFAULT_PERFORMANCE_REGISTRY.specs


@dataclass(frozen=True, slots=True)
class ScriptRun:
    """Outcome of one catalog script, including whether the deadline cut it off."""

    returncode: int
    stdout: str
    stderr: str
    timed_out: bool


def run_script(script: Path, python: Path, cwd: Path, timeout_s: int) -> ScriptRun:
    """Run one catalog script under a hard deadline.

    This call used to have no ``timeout``: a single hanging check stopped the whole
    suite forever, and "still running" is not distinguishable from "passed" by anything
    watching the gate. A timeout is reported as a failure with the output captured up to
    that point, so the run ends red instead of never ending.
    """

    try:
        proc = subprocess.run(
            [str(python), str(script)],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout if isinstance(exc.stdout, str) else ""
        stderr = exc.stderr if isinstance(exc.stderr, str) else ""
        return ScriptRun(-1, stdout, stderr, True)
    return ScriptRun(proc.returncode, proc.stdout or "", proc.stderr or "", False)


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

    pinned_scratch = pin_scratch_root(ROOT.parent)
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
        result = run_script(path, PY, ROOT, spec.timeout_s)
        elapsed = time.perf_counter() - started
        ok = result.returncode == 0 and not result.timed_out
        run_results.append(
            PerformanceRunResult(
                spec.id,
                "PASS" if ok else "FAIL",
                return_code=result.returncode,
            )
        )
        status = "  ok  " if ok else " FAIL "
        print(f"[{status}] {spec.script:<24} {spec.description}  ({elapsed:.1f}s)", flush=True)
        if not ok:
            # A failing measurement is reported; only asserting checks gate.
            if result.timed_out:
                print(f"         exit=timeout after {spec.timeout_s}s (deadline from the spec)")
            else:
                print(f"         exit={result.returncode}")
            tail = (result.stdout or "").strip().splitlines()[-6:]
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
