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
# P-168: two journeys, not one. The settings journey proves the packaged Core can
# serve the settings contract; the memory journey proves the packaged Core can carry
# a conversation, write memory, forget it and re-learn it. One journey would let a
# whole half of the app go unchecked while the member still said "ok".
JOURNEYS = (
    ("ui", ROOT / "core" / "scripts" / "e2e_ui.py"),
    ("memory", ROOT / "core" / "scripts" / "e2e_memory.py"),
)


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
    stale = EXE.stat().st_mtime < _newest_source_mtime()
    failures: list[str] = []
    for name, script in JOURNEYS:
        started = time.perf_counter()
        result = subprocess.run(
            [sys.executable, str(script)],
            cwd=str(ROOT / "core"),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=900,
        )
        elapsed = time.perf_counter() - started
        target = [
            line
            for line in (result.stdout or "").splitlines()
            if line.strip().startswith("E2E_TARGET")
        ]
        for line in target:
            print(line.strip())
        if result.returncode != 0:
            print(f"PACKAGED_JOURNEY_FAILED {name} after {elapsed:.1f}s")
            for line in (result.stdout or "").strip().splitlines()[-8:]:
                print(f"| {line}")
            stderr_lines = (result.stderr or "").strip().splitlines()
            if stderr_lines:
                print(f"| {stderr_lines[-1]}")
            failures.append(name)
            continue
        print(f"PACKAGED_JOURNEY_OK {name} in {elapsed:.1f}s")
    if failures:
        print(f"PACKAGED_JOURNEY_FAILED: {', '.join(failures)}")
        return 1
    if stale:
        print("PACKAGED_JOURNEY_STALE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())