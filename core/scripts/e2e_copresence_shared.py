"""Run the E9 shared-activity journey (joint attention -> shared progress).

Run: uv run --project core --directory core python scripts/e2e_copresence_shared.py

The shared-activity store had six store-level tests and zero callers for
weeks; this journey is the "capability reaches IPC/runtime" gate for E9 —
the highlight bar, the progress row, pause/resume with waiting_on, and the
negative pin (no session renders no bar) are asserted in a real browser
against a real Core. Wired into perf_all.py so it cannot silently rot.
"""

from __future__ import annotations

from pathlib import Path

from sora.subproc import run_bounded
from sora.toolchain import find_node

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "shell"
E2E = SHELL / "e2e" / "copresence-shared.e2e.mjs"
TIMEOUT_S = 600


def main() -> int:
    if not E2E.exists():
        print(f"{E2E} not found; nothing to run")
        print("COPRESENCE_SHARED_E2E_SKIPPED")
        return 0
    if not (SHELL / "node_modules").exists():
        print("shell/node_modules is absent; run `pnpm install` in shell/ first")
        print("COPRESENCE_SHARED_E2E_SKIPPED")
        return 0

    node = find_node()
    if node is None:
        print("node is not available; the copresence shared journey needs it")
        print("COPRESENCE_SHARED_E2E_NOT_MEASURED")
        return 2

    result = run_bounded(
        [node, "e2e/copresence-shared.e2e.mjs"], cwd=SHELL, timeout_s=TIMEOUT_S
    )
    if result.timed_out:
        print(
            f"copresence shared e2e hit its {TIMEOUT_S}s deadline; "
            "the whole process tree was stopped"
        )
        print("COPRESENCE_SHARED_E2E_FAILED")
        return 1

    output = (result.stdout + result.stderr).strip()
    for line in output.splitlines():
        print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:200])

    if result.returncode == 0 and "COPRESENCE_SHARED_E2E_OK" in output:
        steps = [line for line in output.splitlines() if line.startswith("PASS ")]
        if not steps:
            print("OK marker appeared with no PASS lines -- refusing to count that")
            print("COPRESENCE_SHARED_E2E_FAILED")
            return 1
        print(f"copresence shared e2e passed {len(steps)} step(s)")
        print("COPRESENCE_SHARED_E2E_OK")
        return 0

    print(f"copresence shared e2e failed with exit {result.returncode}")
    print("COPRESENCE_SHARED_E2E_FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
