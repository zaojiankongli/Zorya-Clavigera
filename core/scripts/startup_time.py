"""Time the real Core process from launch to SORA_CORE_READY.

open_store() in isolation is not what a user waits for. This launches the actual
entry point the shell uses (python -m sora) and measures wall clock until the
READY line, for a fresh data dir (first run, all migrations) and an existing one
(every later run, maintenance only).

It also measures the frozen PyInstaller build when it exists, because that is the
entry point a shipped user actually launches. The handoff document carried
"frozen startup has never been measured" for several rounds; a throwaway probe
finally measured it and then, being throwaway, could not be re-run. Two entry
points, one script, so the comparison survives.

This is the one measurement in the pass that reports wall-clock milliseconds
rather than statement counts. The question here is literally "how long until the
process can serve", and there is no machine-independent stand-in for that. The
number that matters is the ratio between the two entry points measured on the
same machine, which is why both are reported together.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from sora.scratch import pin_scratch_root_or_force
from sora.subproc import kill_tree

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    PY = Path(sys.executable)


FROZEN_EXE = ROOT.parent / "core" / "dist" / "sora-core" / "sora-core.exe"

from sora.performance import build_performance_metric_report  # noqa: E402


def start_once(data_dir: Path, frozen: bool = False) -> tuple[float, str]:
    if frozen:
        argv = [str(FROZEN_EXE)]
    else:
        argv = [str(PY), "-m", "sora"]
    started = time.perf_counter()
    proc = subprocess.Popen(
        [*argv, "--data-dir", str(data_dir), "--host", "127.0.0.1", "--port", "0"],
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
    )
    try:
        assert proc.stdout is not None
        line = proc.stdout.readline()
        elapsed = time.perf_counter() - started
    finally:
        kill_tree(proc.pid)
        proc.wait(timeout=5)
    return elapsed, line.strip()


def main() -> None:
    pin_scratch_root_or_force()
    parser = argparse.ArgumentParser()
    parser.add_argument("--json-out", type=Path, help="optional metric report destination")
    args = parser.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="sora-ready-"))
    data = tmp / "data"

    cold_runs = []
    for _ in range(3):
        fresh = tmp / f"cold-{len(cold_runs)}"
        elapsed, line = start_once(fresh)
        cold_runs.append(elapsed)
        assert "SORA_CORE_READY" in line, line

    warm_runs = []
    for _ in range(4):
        elapsed, line = start_once(data)
        warm_runs.append(elapsed)
        assert "SORA_CORE_READY" in line, line
    warm_runs = warm_runs[1:]  # first run of this dir is itself a cold start

    print(f"cold start (fresh data dir, {len(cold_runs)} runs):")
    for v in cold_runs:
        print(f"   {v * 1000:7.0f} ms")
    print(f"   median {sorted(cold_runs)[len(cold_runs) // 2] * 1000:.0f} ms")
    print(f"warm start (existing data dir, {len(warm_runs)} runs):")
    for v in warm_runs:
        print(f"   {v * 1000:7.0f} ms")
    print(f"   median {sorted(warm_runs)[len(warm_runs) // 2] * 1000:.0f} ms")
    print()
    print("note: includes interpreter start, framework imports, migrations and maintenance.")
    metric: dict[str, object] = {
        "source": {
            "cold_ms": [round(value * 1000.0, 3) for value in cold_runs],
            "cold_median_ms": round(sorted(cold_runs)[len(cold_runs) // 2] * 1000.0, 3),
            "warm_ms": [round(value * 1000.0, 3) for value in warm_runs],
            "warm_median_ms": round(sorted(warm_runs)[len(warm_runs) // 2] * 1000.0, 3),
        },
        "frozen_available": FROZEN_EXE.exists(),
        "units": "milliseconds",
        "basis": "same-process launch-to-SORA_CORE_READY wall clock",
    }

    # The frozen build is the entry point a shipped user launches. Reported as a
    # same-machine comparison against the source entry point above; a bare
    # millisecond figure on a machine whose wall clock drifts 3x means nothing.
    if not FROZEN_EXE.exists():
        print()
        print(f"frozen build absent ({FROZEN_EXE}); run scripts/build_core_exe.ps1 to compare")
        if args.json_out is not None:
            _write_report(args.json_out, metric)
        print("READY_REACHED_OK")
        return
    frozen_dir = tmp / "frozen"
    frozen_cold = []
    for i in range(3):
        elapsed, line = start_once(frozen_dir / f"cold-{i}", frozen=True)
        frozen_cold.append(elapsed)
        assert "SORA_CORE_READY" in line, line
    frozen_warm = []
    for _ in range(4):
        elapsed, line = start_once(frozen_dir, frozen=True)
        frozen_warm.append(elapsed)
        assert "SORA_CORE_READY" in line, line
    frozen_warm = frozen_warm[1:]
    print()
    print(f"frozen exe cold start ({len(frozen_cold)} runs):")
    for v in frozen_cold:
        print(f"   {v * 1000:7.0f} ms")
    print(f"   median {sorted(frozen_cold)[len(frozen_cold) // 2] * 1000:.0f} ms")
    print(f"frozen exe warm start ({len(frozen_warm)} runs):")
    for v in frozen_warm:
        print(f"   {v * 1000:7.0f} ms")
    print(f"   median {sorted(frozen_warm)[len(frozen_warm) // 2] * 1000:.0f} ms")
    print()
    print("note: PyInstaller onedir is not expected to be slower than the source")
    print("      entry point; both are reported so the comparison is visible.")
    metric["frozen"] = {
        "cold_ms": [round(value * 1000.0, 3) for value in frozen_cold],
        "cold_median_ms": round(
            sorted(frozen_cold)[len(frozen_cold) // 2] * 1000.0,
            3,
        ),
        "warm_ms": [round(value * 1000.0, 3) for value in frozen_warm],
        "warm_median_ms": round(
            sorted(frozen_warm)[len(frozen_warm) // 2] * 1000.0,
            3,
        ),
    }
    if args.json_out is not None:
        _write_report(args.json_out, metric)
    shutil.rmtree(tmp, ignore_errors=True)
    print("READY_REACHED_OK")


def _write_report(path: Path, metrics: dict[str, object]) -> None:
    report = build_performance_metric_report("startup", metrics)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"JSON {path.resolve()}")


if __name__ == "__main__":
    main()
