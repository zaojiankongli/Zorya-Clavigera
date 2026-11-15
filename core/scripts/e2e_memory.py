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

from pathlib import Path

from sora.subproc import run_bounded
from sora.toolchain import find_node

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

    node = find_node()
    if node is None:
        print("node is not available; the browser journey needs it")
        print("SHELL_E2E_NOT_MEASURED")
        return 2

    result = run_bounded([node, "e2e/memory.e2e.mjs"], cwd=SHELL, timeout_s=TIMEOUT_S)
    if result.timed_out:
        print(f"memory e2e hit its {TIMEOUT_S}s deadline; the whole process tree was stopped")
        print("SHELL_E2E_FAILED")
        return 1

    output = (result.stdout + result.stderr).strip()
    # The console cannot encode every character these logs contain.
    for line in output.splitlines():
        print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:200])

    if result.returncode == 0 and "MEMORY_UI_E2E_OK" in output:
        steps = [line for line in output.splitlines() if line.startswith("PASS ")]
        if not steps:
            # The marker alone is not evidence: a journey that prints its OK line
            # without reporting a single step checked nothing.
            print("SHELL_E2E_OK appeared with no PASS lines -- refusing to count that")
            print("SHELL_E2E_FAILED")
            return 1
        print(f"shell e2e passed {len(steps)} step(s)")
        print("SHELL_E2E_OK")
        return 0

    print(f"e2e failed with exit {result.returncode}")
    artifacts = ROOT / "output" / "playwright" / "memory"
    if (artifacts / "failure.txt").exists():
        print(f"   see {artifacts / 'failure.txt'} and failure.png")
    print("SHELL_E2E_FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
