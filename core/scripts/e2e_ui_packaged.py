"""Run one browser journey against the PACKAGED Core (P-167).

P-166 gave every journey one switch (`SORA_E2E_CORE_EXE`), but nothing in the
regular gate ever set it: the packaged binary was exercised only when somebody
remembered to run it by hand. This member does that on every perf run, and it is
honest about the two ways it cannot:

- **no artifact** -> `PERF_MEMBER_SKIPPED: ...` and exit 0. perf_all.py records that
  as a SKIP (not a pass), so "the gate ran" never silently means "the artifact was
  checked";
- **artifact older than the source** -> `WARNING ...` + `PACKAGED_JOURNEY_STALE`, then
  run anyway: a stale artifact still proves something real, but the report must say
  the current source was not what it measured (same rule as frozen_staleness).
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from sora.scratch import pin_scratch_root, scratch_root_is_worktree  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
EXE = ROOT / "core" / "dist" / "sora-core" / "sora-core.exe"
SOURCE = ROOT / "core" / "src" / "sora"
JOURNEY = ROOT / "core" / "scripts" / "e2e_ui.py"


def _newest_source_mtime() -> float:
    newest = 0.0
    for path in SOURCE.rglob("*.py"):
        newest = max(newest, path.stat().st_mtime)
    return newest


def main() -> int:
    pin_scratch_root(ROOT)
    if scratch_root_is_worktree(ROOT):
        print(
            "WARNING scratch root is still inside the worktree; this run writes"
            " temporary data into the repository",
            file=sys.stderr,
        )
    if not EXE.exists():
        print(f"PERF_MEMBER_SKIPPED: no packaged Core at {EXE.relative_to(ROOT)}")
        print("build it with: powershell -ExecutionPolicy Bypass -File scripts/build_core_exe.ps1")
        return 0
    age_hours = (time.time() - EXE.stat().st_mtime) / 3600
    if EXE.stat().st_mtime < _newest_source_mtime():
        print(
            f"WARNING packaged Core is older than core/src/sora ({age_hours:.1f}h) --"
            " this journey measures the OLD build",
        )
    env = dict(os.environ)
    env["SORA_E2E_CORE_EXE"] = str(EXE)
    started = time.perf_counter()
    result = subprocess.run(
        [sys.executable, str(JOURNEY)],
        cwd=str(ROOT / "core"),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=900,
    )
    elapsed = time.perf_counter() - started
    for line in (result.stdout or "").splitlines():
        if line.startswith("E2E_TARGET") or line.startswith("   PASS") or "ok" in line:
            print(line)
    if result.returncode != 0:
        tail = (result.stdout or "").strip().splitlines()[-8:]
        for line in tail:
            print(f"| {line}")
        stderr_lines = (result.stderr or "").strip().splitlines()
        if stderr_lines:
            print(f"| {stderr_lines[-1]}")
        print(f"PACKAGED_JOURNEY_FAILED after {elapsed:.1f}s")
        return 1
    print(f"PACKAGED_JOURNEY_OK in {elapsed:.1f}s")
    if EXE.stat().st_mtime < _newest_source_mtime():
        print("PACKAGED_JOURNEY_STALE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())