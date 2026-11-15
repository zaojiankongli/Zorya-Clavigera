"""Run the shell goal end-to-end journey against a real Core.

Run: uv run --project core --directory core python scripts/e2e_goal.py

Same stack as the other shell journeys: a real Core process, the real WebSocket
protocol, the real Vue shell in a real browser. The journey proves the half that
did not exist before this slice -- the Core goal lifecycle (propose -> accept ->
explain) finally has a window in the shell, so her proposals are visible and can
be accepted, and her reasons can be asked for.

It skips with a clear message when shell/node_modules is absent rather than
reporting a false failure on a machine that has not run pnpm install.
"""

from __future__ import annotations

from pathlib import Path

from sora.subproc import run_bounded
from sora.toolchain import find_node

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "shell"
E2E = SHELL / "e2e" / "goal.e2e.mjs"
TIMEOUT_S = 600


def main() -> int:
    if not E2E.exists():
        print(f"{E2E} not found; nothing to run")
        print("GOAL_UI_E2E_SKIPPED")
        return 0
    if not (SHELL / "node_modules").exists():
        print("shell/node_modules is absent; run pnpm install in shell/ first")
        print("GOAL_UI_E2E_SKIPPED")
        return 0

    node = find_node()
    if node is None:
        print("node is not available; the browser journey needs it")
        print("GOAL_UI_E2E_NOT_MEASURED")
        return 2

    result = run_bounded([node, "e2e/goal.e2e.mjs"], cwd=SHELL, timeout_s=TIMEOUT_S)
    if result.timed_out:
        print(f"goal e2e hit its {TIMEOUT_S}s deadline; the whole process tree was stopped")
        print("GOAL_UI_E2E_FAILED")
        return 1

    output = (result.stdout + result.stderr).strip()
    for line in output.splitlines():
        print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:200])

    if result.returncode == 0 and "GOAL_UI_E2E_OK" in output:
        steps = [line for line in output.splitlines() if line.startswith("PASS ")]
        if not steps:
            print("GOAL_UI_E2E_OK appeared with no PASS lines -- refusing to count that")
            print("GOAL_UI_E2E_FAILED")
            return 1
        print(f"goal e2e passed {len(steps)} step(s)")
        print("GOAL_UI_E2E_OK")
        return 0

    print(f"e2e failed with exit {result.returncode}")
    artifacts = ROOT / "output" / "playwright" / "goal"
    if (artifacts / "failure.txt").exists():
        print(f"   see {artifacts / 'failure.txt'} and failure.png")
    print("GOAL_UI_E2E_FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
