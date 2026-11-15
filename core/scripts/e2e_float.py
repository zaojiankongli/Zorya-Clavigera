"""Run the float-window (桌面陪伴) browser journey against a real Core.

Run: uv run --project core --directory core python scripts/e2e_float.py

P-06 says the native window and the float window were never verified on a real
machine. The native chrome cannot be measured here, but the float APP can: it is a
separate entry (float.html) that renders the same chat column in a 380x600 box, and
it is the surface most likely to break -- every change to the chat column lands in a
360px-wide, 260px-tall pane, and a control under the panel edge is a control the
user cannot reach.

It skips with a clear message when shell/node_modules is absent rather than
reporting a false failure on a machine that has not run pnpm install.
"""

from __future__ import annotations

from pathlib import Path

from sora.subproc import run_bounded
from sora.toolchain import find_node

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "shell"
E2E = SHELL / "e2e" / "float.e2e.mjs"
TIMEOUT_S = 600


def main() -> int:
    if not E2E.exists():
        print(f"{E2E} not found; nothing to run")
        print("SHELL_FLOAT_E2E_SKIPPED")
        return 0
    if not (SHELL / "node_modules").exists():
        print("shell/node_modules is absent; run pnpm install in shell/ first")
        print("SHELL_FLOAT_E2E_SKIPPED")
        return 0

    node = find_node()
    if node is None:
        print("node is not available; the browser journey needs it")
        print("SHELL_FLOAT_E2E_NOT_MEASURED")
        return 2

    result = run_bounded([node, "e2e/float.e2e.mjs"], cwd=SHELL, timeout_s=TIMEOUT_S)
    if result.timed_out:
        print(f"float e2e hit its {TIMEOUT_S}s deadline; the whole process tree was stopped")
        print("SHELL_FLOAT_E2E_FAILED")
        return 1

    output = (result.stdout + result.stderr).strip()
    for line in output.splitlines():
        print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:200])

    if result.returncode == 0 and "FLOAT_UI_E2E_OK" in output:
        steps = [line for line in output.splitlines() if line.startswith("PASS  ")]
        if not steps:
            print("SHELL_FLOAT_E2E_OK appeared with no PASS lines -- refusing to count that")
            print("SHELL_FLOAT_E2E_FAILED")
            return 1
        print(f"float e2e passed {len(steps)} step(s)")
        print("SHELL_FLOAT_E2E_OK")
        return 0

    print(f"e2e failed with exit {result.returncode}")
    artifacts = ROOT / "output" / "playwright" / "float"
    if (artifacts / "failure.txt").exists():
        print(f"   see {artifacts / 'failure.txt'} and failure.png")
    print("SHELL_FLOAT_E2E_FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
