"""Run Core's skills contract over a real WebSocket, with no browser (P-358).

Wrapping `shell/e2e/core-skills.e2e.mjs`, which is the home for the skills commands that
only had unit tests: the browser panel journey stubs the Tauri bridge, so `skill.list` /
`skill.explain` / `skill.competence` were never spoken to a real Core. P-357 bolted two of
those calls onto `ui.e2e.mjs`; this member is where they belong, and it adds the other
three contracts.

No playwright, no vite, no page -- the checks are protocol contracts, and a page would
only add ways to fail for a reason that is not the contract.

Skips with a clear message when shell/node_modules is absent, the same convention every
other journey wrapper follows (a machine that has not run `pnpm install` must not report a
false failure).

运行: cd core && uv run python scripts/e2e_core_skills.py
"""

from __future__ import annotations

from pathlib import Path

from sora.scratch import pin_scratch_root_or_force
from sora.subproc import run_bounded
from sora.toolchain import find_node

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "shell"
E2E = SHELL / "e2e" / "core-skills.e2e.mjs"
TIMEOUT_S = 300

#: The journey's own marker. A run that prints PASS lines but not this one has not
#: finished; one that prints the marker with no PASS lines checked nothing.
MARKER = "CORE_SKILLS_E2E_OK"


def main() -> int:
    pin_scratch_root_or_force()
    if not E2E.exists():
        print(f"{E2E} not found; nothing to run")
        print("CORE_SKILLS_E2E_SKIPPED")
        return 0
    if not (SHELL / "node_modules").exists():
        print("shell/node_modules is absent; run `pnpm install` in shell/ first")
        print("CORE_SKILLS_E2E_SKIPPED")
        return 0

    node = find_node()
    if node is None:
        print("node is not available; the core-skills journey needs it")
        print("CORE_SKILLS_E2E_NOT_MEASURED")
        return 2

    result = run_bounded(
        [node, f"e2e/{E2E.name}"], cwd=SHELL, timeout_s=TIMEOUT_S
    )
    if result.timed_out:
        print(f"core-skills e2e hit its {TIMEOUT_S}s deadline; the process tree was stopped")
        print("CORE_SKILLS_E2E_FAILED")
        return 1

    output = (result.stdout + result.stderr).strip()
    for line in output.splitlines():
        print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:200])

    steps = [line for line in output.splitlines() if line.startswith("PASS")]
    if result.returncode == 0 and MARKER in output and steps:
        print(f"core skills e2e passed {len(steps)} step(s)")
        print("CORE_SKILLS_E2E_OK")
        return 0
    if result.returncode == 0 and MARKER in output and not steps:
        print("the marker appeared with no PASS lines -- refusing to count that")
    print("CORE_SKILLS_E2E_FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
