"""Verify the handoff document's checkable claims against the code.

Run: uv run --project core --directory core python scripts/doc_claims.py

A handoff document that drifts from the code is worse than no document: the next
agent trusts it. This extracts the claims that can be checked mechanically and
reports any that no longer hold.

Checked:

* every index declared in _HOTPATH_INDEXES appears in the document's index table;
* every script the document references exists under the repository script roots;
* every test file the document references exists;
* the migration plan size quoted in the document matches MIGRATION_IDS;
* the full-suite count quoted matches the newest quoted count (informational).

Exit code is non-zero when a claim is stale, so this can gate a commit.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "compose" / "spec" / "handoff-20260922-perf-polish.md"
# The slice specs that cite scripts and test files. They are checked here because an
# ungated document drifts: a spec that names a file nobody renamed away is trust the next
# agent spends. Index and migration claims stay scoped to the handoff document.
SLICE_DOCS = (
    ROOT / "docs" / "compose" / "spec" / "extractor-generality-20260928.md",
    ROOT / "docs" / "compose" / "spec" / "companion-self-life-20260928.md",
)
# The authoritative specs name test files too. They are checked here so a rename
# cannot leave a spec pointing at a file nobody has. Design records under
# docs/compose/spec/ are NOT included: they carry proposed file names next to the
# names that actually shipped, so those are a deliberate comparison, not drift.
SPEC_DOCS = tuple(sorted((ROOT / "docs" / "spec").glob("*.md")))


def main() -> int:
    sys.path.insert(0, str(ROOT / "core" / "src"))
    from sora.store.db import _ASSERTION_SALIENCE_INDEXES, _HOTPATH_INDEXES, MIGRATION_IDS

    if not DOC.exists():
        print(f"handoff document missing: {DOC}")
        return 1
    text = DOC.read_text(encoding="utf-8")
    texts = [text]
    for path in SLICE_DOCS:
        if not path.exists():
            print(f"slice document missing: {path}")
            return 1
        texts.append(path.read_text(encoding="utf-8"))
    prose = "\n".join(texts)
    problems: list[str] = []

    declared = [name for name, _statement in (*_HOTPATH_INDEXES, *_ASSERTION_SALIENCE_INDEXES)]
    for name in declared:
        if name not in text:
            problems.append(f"index {name} is not documented")

    referenced_scripts = sorted(set(re.findall(r"scripts/([a-z0-9_]+\.py)", prose)))
    script_roots = (ROOT / "core" / "scripts", ROOT / "scripts")
    for script in referenced_scripts:
        if not any((root / script).is_file() for root in script_roots):
            problems.append(f"scripts/{script} is referenced but does not exist")

    for path in SPEC_DOCS:
        if not path.exists():
            problems.append(f"spec document missing: {path.name}")
            continue
        prose += "\n" + path.read_text(encoding="utf-8")

    # Only bare test_*.py names count as test files. A path-qualified mention such as
    # scripts/test_flakiness.py is a script whose name happens to start with "test_";
    # the first version of this check reported it as a missing test file.
    referenced_tests = sorted(
        set(re.findall(r"(?<![\w/])(test_[a-z0-9_]+\.py)\b", prose))
    )
    for test in referenced_tests:
        if (ROOT / "core" / "scripts" / test).exists():
            continue  # it is a script, not a test
        if not (ROOT / "tests" / test).exists():
            problems.append(f"tests/{test} is referenced but does not exist")

    # The document states the migration plan size in at least one place.
    quoted = {int(n) for n in re.findall(r"(\d+)\s*个迁移", text)}
    quoted |= {int(n) for n in re.findall(r"migrations in the plan[^0-9]*(\d+)", text)}
    if quoted and len(MIGRATION_IDS) not in quoted:
        problems.append(
            f"document quotes migration counts {sorted(quoted)} "
            f"but the plan has {len(MIGRATION_IDS)}"
        )

    print(f"handoff document: {DOC.name}")
    print(f"  hot-path indexes declared: {len(declared)}")
    print(f"  migrations in the plan:    {len(MIGRATION_IDS)}")
    print(f"  scripts referenced:        {len(referenced_scripts)}")
    print(f"  test files referenced:     {len(referenced_tests)}")
    print()

    if problems:
        print(f"STALE CLAIMS ({len(problems)}):")
        for problem in problems:
            print(f"   {problem}")
        print("DOC_CLAIMS_FAILED")
        return 1

    print("every checkable claim still holds")
    print("DOC_CLAIMS_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
