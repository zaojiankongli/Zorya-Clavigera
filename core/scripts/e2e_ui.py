"""Run the shell's settings-journey browser test (onboarding -> chat -> backup -> lineage).

Run: uv run --project core --directory core python scripts/e2e_ui.py

This is the journey the memory e2e does not cover: the diagnostics read, a backup that is
created and then verified, the lineage identity panel, and the memory search round-trip.
It existed as ``shell/e2e/ui.e2e.mjs`` for weeks as a script nothing ran -- its first
assertion targeted a heading the shell no longer renders, so every run died at step 1 and
no gate noticed. Running it (2026-10-06) turned up nine dead locations plus two harness
defects (it never closed the browser on failure, and killing the ``pnpm`` wrapper left the
real vite process holding :1420 for the next run).

Wired into perf_all.py so it cannot silently rot again. Skips with a clear message when
shell/node_modules is absent rather than reporting a false failure on a machine that has
not run ``pnpm install``.
"""

from __future__ import annotations

from pathlib import Path

from sora.subproc import run_bounded
from sora.toolchain import find_node

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "shell"
E2E = SHELL / "e2e" / "ui.e2e.mjs"
TIMEOUT_S = 600


def main() -> int:
    if not E2E.exists():
        print(f"{E2E} not found; nothing to run")
        print("SHELL_UI_E2E_SKIPPED")
        return 0
    if not (SHELL / "node_modules").exists():
        print("shell/node_modules is absent; run `pnpm install` in shell/ first")
        print("SHELL_UI_E2E_SKIPPED")
        return 0

    node = find_node()
    if node is None:
        print("node is not available; the browser journey needs it")
        print("SHELL_UI_E2E_NOT_MEASURED")
        return 2

    result = run_bounded([node, "e2e/ui.e2e.mjs"], cwd=SHELL, timeout_s=TIMEOUT_S)
    if result.timed_out:
        print(f"ui e2e hit its {TIMEOUT_S}s deadline; the whole process tree was stopped")
        print("SHELL_UI_E2E_FAILED")
        return 1

    output = (result.stdout + result.stderr).strip()
    for line in output.splitlines():
        print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:200])

    if result.returncode == 0 and "UI_E2E_OK" in output:
        steps = [line for line in output.splitlines() if line.startswith("PASS  ")]
        if not steps:
            # The marker alone is not evidence: a journey that prints its OK line
            # without reporting a single step checked nothing.
            print("SHELL_UI_E2E_OK appeared with no PASS lines -- refusing to count that")
            print("SHELL_UI_E2E_FAILED")
            return 1
        print(f"shell ui e2e passed {len(steps)} step(s)")
        print("SHELL_UI_E2E_OK")
        return 0

    print(f"ui e2e failed with exit {result.returncode}")
    print("   screenshots and report.json land in dist/ui-e2e/")
    print("SHELL_UI_E2E_FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
