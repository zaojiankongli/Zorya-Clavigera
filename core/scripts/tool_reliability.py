"""Are the measurement scripts themselves reliable?

Round 30 found perf_baseline.py failed 3 times in 10 with a false exit 1 (a Windows
temp-directory cleanup hitting a pooled SQLite connection). The lesson was that the
measuring tools were never validated. This applies it to the rest: each script is run
several times and its exit codes are reported, so a flaky tool is found here rather
than by someone trusting a red result.

Run: uv run --project core --directory core python scripts/tool_reliability.py
     uv run --project core --directory core python scripts/tool_reliability.py --runs 5
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from sora.subproc import run_bounded

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    PY = Path(sys.executable)

# Fast scripts only by default; the long ones are opt-in via --include-slow.
SCRIPTS: tuple[tuple[str, bool], ...] = (
    ("doc_claims.py", False),
    ("watchdog_check.py", False),
    ("protocol_drift.py", False),
    ("explain_hotpaths.py", False),
    ("prompt_assembly.py", False),
    ("perf_hotpath_ab.py", False),
    ("stmt_attribution.py", False),
    ("perf_baseline.py", False),
    ("db_growth.py", False),
    ("turn_cost.py", False),
    ("first_token.py", True),
    ("cancel_latency.py", True),
    ("startup_time.py", True),
    ("session_stability.py", True),
)


PER_RUN_TIMEOUT_S = 900


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--include-slow", action="store_true")
    args = parser.parse_args()

    failures: list[str] = []
    print(f"{'script':<24} {'runs':>5} {'ok':>4} {'fail':>5}  exit codes")
    for script, slow in SCRIPTS:
        if slow and not args.include_slow:
            print(f"{script:<24} (skipped; pass --include-slow)")
            continue
        codes: Counter[int] = Counter()
        for _ in range(args.runs):
            # Each measured run gets a deadline: this script exists to catch flaky
            # exits, and without one a single hanging member turned "unstable" into
            # "the reliability check itself never finishes".
            result = run_bounded(
                [str(PY), str(ROOT / "scripts" / script)],
                cwd=ROOT,
                timeout_s=PER_RUN_TIMEOUT_S,
            )
            code = -1 if result.timed_out else result.returncode
            codes[code] += 1
            if result.timed_out and len(failures) < 3:
                failures.append(f"{script}: hit its {PER_RUN_TIMEOUT_S}s deadline")
            elif code != 0 and len(failures) < 3:
                tail = (result.stderr or "").strip().splitlines()[-4:]
                failures.append(f"{script}: " + " / ".join(tail))
        ok = codes.get(0, 0)
        bad = args.runs - ok
        flag = "" if bad == 0 else "   <-- FLAKY"
        print(f"{script:<24} {args.runs:>5} {ok:>4} {bad:>5}  {dict(codes)}{flag}", flush=True)

    print()
    if failures:
        print("first failures seen:")
        for line in failures:
            print("   " + line.encode("ascii", "backslashreplace").decode("ascii"))
        print("TOOL_RELIABILITY_FLAKY")
        return 1
    print("every script produced the same exit code on every run")
    print("TOOL_RELIABILITY_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())