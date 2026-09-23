"""Run the shell's browser end-to-end test against a real Core.

Run: uv run --project core --directory core python scripts/e2e_memory.py

This is the only check in the repository that exercises the whole stack at once: a real
uvicorn Core process, the real WebSocket protocol, the real Vue shell in a real browser,
and the real memory UI. Everything else is either Python-only or shell-only.

It was written long ago and then never run. When it was finally run (round 39) it was
broken three separate ways, and behind the broken test sat a real product defect: the
shell never cleared activeRunId after a normal reply, so only one message could be sent
per page load. No other check could have caught that - the Python tests stop at the
protocol, and `pnpm build` only proves the shell compiles.

Because of that, this script is deliberately noisy on failure: it prints the harness's
own PASS lines and the tail of the failure, and the harness writes
output/playwright/memory/failure.png plus failure.txt (error + browser console errors +
the full page text) on any failure.

It skips with a clear message when shell/node_modules is absent rather than reporting a
false failure on a machine that has not run `pnpm install`.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "shell"
E2E = SHELL / "e2e" / "memory.e2e.mjs"
TIMEOUT_S = 600


def main() -> int:
    if not E2E.exists():
        print(f"{E2E} not found; nothing to run")
        print("SHELL_E2E_SKIPPED")
        return 0
    if not (SHELL / "node_modules").exists():
        print("shell/node_modules is absent; run `pnpm install` in shell/ first")
        print("SHELL_E2E_SKIPPED")
        return 0

    try:
        proc = subprocess.run(
            ["node", "e2e/memory.e2e.mjs"],
            cwd=str(SHELL),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=True,
            timeout=TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        # A hang here is itself the finding: the harness has no internal deadline on the
        # whole run, only per-locator timeouts.
        print(f"e2e did not finish within {TIMEOUT_S}s")
        print("SHELL_E2E_FAILED")
        return 1

    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    # The console cannot encode every character these logs contain.
    for line in output.splitlines():
        print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:200])

    if proc.returncode == 0 and "MEMORY_UI_E2E_OK" in output:
        steps = [line for line in output.splitlines() if line.startswith("PASS ")]
        print(f"shell e2e passed {len(steps)} step(s)")
        print("SHELL_E2E_OK")
        return 0

    print(f"e2e failed with exit {proc.returncode}")
    artifacts = ROOT / "output" / "playwright" / "memory"
    if (artifacts / "failure.txt").exists():
        print(f"   see {artifacts / 'failure.txt'} and failure.png")
    print("SHELL_E2E_FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
