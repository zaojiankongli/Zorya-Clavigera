"""Time the real Core process from launch to SORA_CORE_READY.

open_store() in isolation is not what a user waits for. This launches the actual
entry point the shell uses (python -m sora) and measures wall clock until the
READY line, for a fresh data dir (first run, all migrations) and an existing one
(every later run, maintenance only).
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    PY = Path(sys.executable)


def start_once(data_dir: Path) -> tuple[float, str]:
    started = time.perf_counter()
    proc = subprocess.Popen(
        [str(PY), "-m", "sora", "--data-dir", str(data_dir), "--host", "127.0.0.1", "--port", "0"],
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
        proc.kill()
        proc.wait(timeout=5)
    return elapsed, line.strip()


def main() -> None:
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
    print("READY_REACHED_OK")


if __name__ == "__main__":
    main()
