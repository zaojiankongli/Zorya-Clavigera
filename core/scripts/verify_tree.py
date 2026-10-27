"""一条命令跑完整棵树（P-280）。

P-244 把 `e2e_ui` 弄红了三十多片，因为「整棵树还绿吗」这件事只在我想起来的时候才做。
这个脚本把它变成一条命令：每一道门都跑，逐条打印 OK/FAIL，最后给一个总数与退出码。

它**不替代** `perf_all.py`（那个带性能与冻结产物）；它覆盖的是更便宜、
但更容易被忘记的那一半：lint、全量 pytest、文档账目、壳的 lint 与构建。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: P-280: python-script gates run through sys.executable -- a bare `python` landed on a
#: different interpreter without `sora`, so three gates failed for the wrong reason.
GATES: list[tuple[str, list[str]]] = [
    ("ruff", ["ruff", "check", "src", "../tests", "scripts", "../scripts"]),
    ("pytest", ["pytest", "-q"]),
    ("doc_claims", [sys.executable, "scripts/doc_claims.py"]),
    ("shell_lint", [sys.executable, "scripts/shell_lint.py"]),
    ("shell_build", [sys.executable, "scripts/shell_build.py"]),
]


#: P-281: the browser journeys were the half this script did not cover -- and the half
#: where P-244 hid a regression for thirty slices. Slower, so --fast skips them.
JOURNEYS: list[tuple[str, list[str]]] = [
    ("e2e_inner_space", [sys.executable, "scripts/e2e_inner_space.py"]),
    ("e2e_memory", [sys.executable, "scripts/e2e_memory.py"]),
    ("e2e_ui", [sys.executable, "scripts/e2e_ui.py"]),
    ("e2e_life_project", [sys.executable, "scripts/e2e_life_project.py"]),
    ("e2e_appearance", [sys.executable, "scripts/e2e_appearance.py"]),
]


#: P-283: the performance/冻结 artefact gates live in perf_all.py. They are the slowest and
#: the least-run, so they get their own opt-in group: --perf runs the quick profile.
PERF: list[tuple[str, list[str]]] = [
    ("perf_all_quick", [sys.executable, "scripts/perf_all.py", "--quick"]),
]


def main() -> int:
    failed: list[str] = []
    partial: list[str] = []
    selected = list(GATES)
    if "--fast" not in sys.argv:
        selected += JOURNEYS
    if "--perf" in sys.argv:
        selected += PERF
    for name, argv in selected:
        print(f"== {name}", flush=True)
        result = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True)  # noqa: S603
        tail = (result.stdout or result.stderr or "").strip().splitlines()[-1:]
        print("   " + (tail[0] if tail else ""), flush=True)
        # P-284: a gate that skipped work did not pass. perf_all reports skips on
        # its last line; calling that OK is how a quarter of the tree went unmeasured.
        last = tail[0] if tail else ""
        skips_work = "partial:" in last or "step(s) skipped" in last
        if skips_work and "--allow-skips" not in sys.argv:
            partial.append(name)
        if result.returncode != 0:
            failed.append(name)
    print()
    if partial:
        print("VERIFY_TREE_PARTIAL " + ", ".join(partial) + " (skipped work is not a pass)")
    if failed:
        print("VERIFY_TREE_FAIL " + ", ".join(failed))
        return 1
    if partial:
        return 1
        return 1
    # P-281: the count must come from what actually ran, not from the static list.
    print(f"VERIFY_TREE_OK {len(selected)} gate(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
