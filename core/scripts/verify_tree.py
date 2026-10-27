"""One command for the whole tree (P-280, P-285).

Why this exists: P-244 turned `e2e_ui` red and it stayed red for thirty slices,
because "is the whole tree still green?" was something a person had to remember.

What it is NOT: a replacement for `perf_all.py`. It covers the cheap half (lint, the
full pytest run, the document ledgers, the shell lint/build, the browser journeys) and
optionally the perf group.

P-285 built two lessons in:

- A gate that SKIPPED work did not pass. `perf_all --quick` skips long scenarios on
  purpose, so those skips are named "(quick profile)" and are not counted as unmeasured;
  any other skip is PARTIAL and the run exits non-zero.
- A STALE frozen artifact is a failing gate even though the member reports PASS: the
  phrase `STALE ARTIFACTS` on stdout is treated as failure.

Flags: --light (lint only), --fast (no journeys), --perf (add perf_all --quick),
--allow-skips (accept skipped work).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: Python-script gates run through sys.executable: a bare `python` once landed on a
#: different interpreter without `sora`, so three gates failed for the wrong reason.
GATES: list[tuple[str, list[str]]] = [
    ("ruff", ["ruff", "check", "src", "../tests", "scripts", "../scripts"]),
    ("pytest", ["pytest", "-q"]),
    ("doc_claims", [sys.executable, "scripts/doc_claims.py"]),
    ("shell_lint", [sys.executable, "scripts/shell_lint.py"]),
    ("shell_build", [sys.executable, "scripts/shell_build.py"]),
]

JOURNEYS: list[tuple[str, list[str]]] = [
    ("e2e_inner_space", [sys.executable, "scripts/e2e_inner_space.py"]),
    ("e2e_memory", [sys.executable, "scripts/e2e_memory.py"]),
    ("e2e_ui", [sys.executable, "scripts/e2e_ui.py"]),
    ("e2e_life_project", [sys.executable, "scripts/e2e_life_project.py"]),
    ("e2e_appearance", [sys.executable, "scripts/e2e_appearance.py"]),
]

PERF: list[tuple[str, list[str]]] = [
    ("perf_all_quick", [sys.executable, "scripts/perf_all.py", "--quick"]),
]

LIGHT: list[tuple[str, list[str]]] = [GATES[0]]


def main() -> int:
    """Run the selected gates and say plainly what happened."""

    if "--light" in sys.argv:
        selected = list(LIGHT)
    elif "--fast" in sys.argv:
        selected = list(GATES)
    else:
        selected = GATES + JOURNEYS
    if "--perf" in sys.argv:
        selected = list(selected) + PERF

    failed: list[str] = []
    partial: list[str] = []

    for name, argv in selected:
        print(f"== {name}", flush=True)
        result = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True)  # noqa: S603
        stdout = result.stdout or ""
        tail = (stdout or result.stderr or "").strip().splitlines()[-1:]
        print("   " + (tail[0] if tail else ""), flush=True)

        if result.returncode != 0:
            failed.append(name)
            continue
        if "STALE ARTIFACTS" in stdout:
            failed.append(name + ":stale-artifact")
            continue
        last = tail[0] if tail else ""
        quick_skips = "(quick profile)" in last
        skipped_work = ("partial:" in last or "step(s) skipped" in last) and not quick_skips
        if skipped_work and "--allow-skips" not in sys.argv:
            partial.append(name)

    print()
    if partial:
        print("VERIFY_TREE_PARTIAL " + ", ".join(partial) + " (skipped work is not a pass)")
    if failed:
        print("VERIFY_TREE_FAIL " + ", ".join(failed))
    if failed or partial:
        return 1
    print(f"VERIFY_TREE_OK {len(selected)} gate(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
