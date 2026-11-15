"""Run the shell's shared-project life journey browser test against a real Core.

Covers: turn -> evidence.recent -> next step -> interrupt -> restart recovery.

Run: uv run --project core --directory core python scripts/e2e_life_project.py

Part of the same class as ``e2e_ui.py``: ``shell/e2e/life-project.e2e.mjs`` drives a journey no
Python test can reach, but until now nothing in the repository ran it -- which is how
``ui.e2e.mjs`` ended up asserting on a heading the shell had stopped rendering weeks
earlier, green the whole time because it was never in a gate. Wrapping each one and
registering it in ``sora.performance`` is what keeps that from recurring.

Skips with a clear message when shell/node_modules is absent rather than reporting a
false failure on a machine that has not run ``pnpm install``.
"""

from __future__ import annotations

from pathlib import Path

from sora.subproc import run_bounded
from sora.toolchain import find_node

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "shell"
E2E = SHELL / "e2e" / "life-project.e2e.mjs"
TIMEOUT_S = 900


def main() -> int:
    if not E2E.exists():
        print(f"{E2E} not found; nothing to run")
        print("LIFE_PROJECT_E2E_SKIPPED")
        return 0
    if not (SHELL / "node_modules").exists():
        print("shell/node_modules is absent; run `pnpm install` in shell/ first")
        print("LIFE_PROJECT_E2E_SKIPPED")
        return 0

    node = find_node()
    if node is None:
        print("node is not available; the browser journey needs it")
        print("LIFE_PROJECT_E2E_NOT_MEASURED")
        return 2

    result = run_bounded([node, "e2e/life-project.e2e.mjs"], cwd=SHELL, timeout_s=TIMEOUT_S)
    if result.timed_out:
        print(f"life-project e2e hit its {TIMEOUT_S}s deadline; the whole process tree was stopped")
        print("LIFE_PROJECT_E2E_FAILED")
        return 1

    output = (result.stdout + result.stderr).strip()
    for line in output.splitlines():
        print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:200])

    if result.returncode == 0 and "LIFE_PROJECT_E2E_OK" in output:
        steps = [line for line in output.splitlines() if line.startswith("PASS")]
        if not steps:
            # The marker alone is not evidence: a journey that prints its OK line
            # without reporting a single step checked nothing.
            print("LIFE_PROJECT_E2E_OK appeared with no PASS lines -- refusing to count that")
            print("LIFE_PROJECT_E2E_FAILED")
            return 1
        print(f"life-project e2e passed {len(steps)} step(s)")
        print("LIFE_PROJECT_E2E_OK")
        return 0

    print(f"life-project e2e failed with exit {result.returncode}")
    print("LIFE_PROJECT_E2E_FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
