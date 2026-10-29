"""Run the suite repeatedly and report flaky tests or hangs.

Run: uv run --project core --directory core python scripts/test_flakiness.py --runs 3

A test that fails intermittently is worse than no test: it teaches people to re-run
until green, which hides real failures. This runs the whole suite several times,
collects the FAILED lines from each run, and labels a test ALWAYS (fails every run,
i.e. genuinely broken) versus FLAKY (fails sometimes).

It also guards against hangs: a run that exceeds --budget seconds is killed and
reported, with the last verbose line naming the test it stopped at. Two hangs have
been observed in this repository (rounds 3 and 32) and neither was reproducible on
demand, so the budget is what turns a lost hour into a named test.

Verbose output is streamed to output/hang-hunt-verbose.txt so the last line survives
killing the child process, and tests/conftest.py arms a faulthandler watchdog that
writes a stack dump to output/test-watchdog.txt when a single test exceeds its budget -
that dump names the stuck test and line without needing this script at all.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = ROOT / "core" / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    PY = Path(sys.executable)
OUT = ROOT / "output" / "hang-hunt-verbose.txt"


def run_suite(budget_s: int) -> tuple[int, list[str], bool, str]:
    """Returns (exit code, failed test ids, hung, last verbose line)."""
    OUT.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONFAULTHANDLER"] = "1"
    started = time.perf_counter()
    with OUT.open("w", encoding="utf-8", errors="replace") as sink:
        proc = subprocess.Popen(
            [
                str(PY), "-X", "faulthandler", "-m", "pytest",
                "-c", "core/pyproject.toml", "-v", "--no-header", "-p", "no:cacheprovider",
            ],
            cwd=str(ROOT),
            stdout=sink,
            stderr=subprocess.STDOUT,
            env=env,
        )
        hung = False
        while proc.poll() is None:
            if time.perf_counter() - started > budget_s:
                proc.kill()
                proc.wait(timeout=30)
                hung = True
                break
            time.sleep(1)
        code = proc.returncode if not hung else -1

    text = OUT.read_text(encoding="utf-8", errors="replace")
    # pytest prints the short summary as "FAILED <nodeid>", and on Windows the nodeid
    # can use backslashes. The first version only matched forward slashes in practice
    # because it ran with -q; under -v the ids differ, so both separators are accepted.
    failed = sorted(set(re.findall(r"^FAILED\s+(\S+)", text, re.MULTILINE)))
    if not failed:
        failed = sorted(
            set(re.findall(r"^\S*\s*(\S+::\S+)\s+FAILED", text, re.MULTILINE))
        )
    lines = [line for line in text.splitlines() if line.strip()]
    last = lines[-1] if lines else "(no output)"
    return code, failed, hung, last


def main() -> int:
    # P-378: this script spawns children, and on this machine
    # `tempfile.gettempdir()` resolves to `core/` (measured) -- the child inherits
    # TEMP/TMP, so the redirect has to happen before anything is created or spawned.
    # P-379: `or_force` also covers the case the probing pin cannot -- it returns None
    # when every candidate base refuses the probe write, and that used to be read here
    # as "proceed".
    from sora.scratch import pin_scratch_root_or_force

    pin_scratch_root_or_force()
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--budget", type=int, default=600, help="seconds per run")
    args = parser.parse_args()

    counts: Counter[str] = Counter()
    hangs = 0
    for i in range(args.runs):
        started = time.perf_counter()
        code, failed, hung, last = run_suite(args.budget)
        elapsed = time.perf_counter() - started
        if hung:
            hangs += 1
            print(f"run {i + 1}/{args.runs}: HUNG after {elapsed:.0f}s")
            tail = last.encode("ascii", "backslashreplace").decode()[:160]
            print(f"    last verbose line: {tail}")
            continue
        for name in failed:
            counts[name] += 1
        status = "ok" if code == 0 else f"{len(failed)} failed"
        print(f"run {i + 1}/{args.runs}: exit={code}  {status}  ({elapsed:.0f}s)", flush=True)
        for name in failed:
            print(f"    {name}")

    print()
    if not counts and not hangs:
        print(f"no failures and no hangs in {args.runs} runs")
        print("TEST_FLAKINESS_OK")
        return 0

    for name, n in counts.most_common():
        label = "ALWAYS" if n == args.runs else "FLAKY"
        print(f"   {n}/{args.runs}  {label:<7} {name}")
    if hangs:
        print(f"   {hangs}/{args.runs}  HANG     (see {OUT.relative_to(ROOT)})")
    flaky = [n for n, c in counts.items() if c < args.runs]
    if flaky or hangs:
        print()
        print("TEST_FLAKINESS_FOUND")
        return 1
    print()
    print("every failure was consistent across runs")
    print("TEST_FLAKINESS_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
