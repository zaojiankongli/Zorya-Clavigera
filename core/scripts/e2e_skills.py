"""Run the skills panel's browser test (§12/§15: view, explain, disable, delete).

Run: uv run --project core --directory core python scripts/e2e_skills.py

``shell/e2e/_skills-panel.e2e.mjs`` was written in round 9 and, like
``ui.e2e.mjs`` before it, was a script nothing ran. The lesson is written into
``e2e_ui.py``'s docstring -- "It existed for weeks as a script nothing ran" --
and this is that lesson applied rather than repeated: a journey that only a
human remembers to run is one that silently rots, and a broken journey looks
exactly like a passing one until someone runs it.

The panel is the only surface where a person can see Core's two verdicts
(``status`` and ``can_claim``) as two separate things, and where the §12
``explain_skill_limit`` answer is legible. If it breaks, Core stays green and
the capability is unreachable -- which is the failure this gate exists to catch.

Skips with a clear message when shell/node_modules is absent rather than
reporting a false failure on a machine that has not run ``pnpm install``.
"""

from __future__ import annotations

from pathlib import Path

from sora.scratch import pin_scratch_root_or_force
from sora.subproc import run_bounded
from sora.toolchain import find_node

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "shell"
E2E = SHELL / "e2e" / "_skills-panel.e2e.mjs"
TIMEOUT_S = 600

# The panel's own marker. A run that prints PASS lines but not this one has not
# finished the journey; one that prints the marker with no PASS lines checked
# nothing. Both are refusals, not successes.
MARKER = "SKILLS_PANEL_E2E_OK"


def main() -> int:
    pin_scratch_root_or_force()
    if not E2E.exists():
        print(f"{E2E} not found; nothing to run")
        print("SKILLS_PANEL_E2E_SKIPPED")
        return 0
    if not (SHELL / "node_modules").exists():
        print("shell/node_modules is absent; run `pnpm install` in shell/ first")
        print("SKILLS_PANEL_E2E_SKIPPED")
        return 0

    node = find_node()
    if node is None:
        print("node is not available; the skills panel journey needs it")
        print("SKILLS_PANEL_E2E_NOT_MEASURED")
        return 2

    result = run_bounded(
        [node, "e2e/_skills-panel.e2e.mjs"], cwd=SHELL, timeout_s=TIMEOUT_S
    )
    if result.timed_out:
        print(f"skills panel e2e hit its {TIMEOUT_S}s deadline; the tree was stopped")
        print("SKILLS_PANEL_E2E_FAILED")
        return 1

    output = result.stdout
    if result.returncode != 0 or MARKER not in output:
        for line in output.splitlines()[-25:]:
            print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:200])
        print(f"skills panel e2e failed with exit {result.returncode}")
        print("screenshot lands in shell/dist/skills-panel.png")
        print("SKILLS_PANEL_E2E_FAILED")
        return 1

    steps = [line for line in output.splitlines() if line.startswith("PASS  ")]
    if not steps:
        # The marker alone is not evidence: a journey that prints its OK line
        # without reporting a single step checked nothing.
        print("SKILLS_PANEL_E2E_OK appeared with no PASS lines -- refusing to count that")
        print("SKILLS_PANEL_E2E_FAILED")
        return 1
    print(f"skills panel e2e passed {len(steps)} step(s)")
    print(MARKER)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
