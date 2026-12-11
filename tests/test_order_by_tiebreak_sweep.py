"""Pin the predicate so a NEW site of this shape cannot arrive unnoticed.

Four rounds of case-by-case judgement produced verdicts that lived only in prose
and in my head. The predicate is the durable artifact: it encodes the shape
(time order + non-monotonic tiebreak) and the severity rule (harmful only when
two rows can share the tie key AND the statement acts on the row it picks).

This test does two things:
  1. Sweeps the tree and asserts every current hit is on a KNOWN list, each with
     a recorded reason why it is safe. A new site reddens the test and forces the
     same analysis rather than silently joining the pile.
  2. Includes a NEGATIVE CONTROL: plants the offender shapes into synthesized
     source and requires the predicate to find them. A predicate that returns
     "no unknown hits" passes vacuously when it is broken, so it must be shown
     to recognise a real offender (round 31's lesson).

Known sites (all judged safe, with the reason):
  capability/skills.py    the find-by-name lookups; production re-points one row
                          per name (measured: 4 saves -> 1 row, same id).
  cognition/store.py       assertion retract; the write path upserts in place
                          (measured: 3 writes -> 1 active row).
  presence/agenda.py       a bounded LIST (LIMIT 50) consumed by iteration, not
                          by position, so a same-tick boundary choice drops one
                          of several equally-valid steps.
"""

from __future__ import annotations

import ast
import pathlib
import re

REPO = pathlib.Path(__file__).resolve().parents[1]
SRC = REPO / "core" / "src"
TESTS_DIR = REPO / "tests"

#: The same hazard shape inside a TEST is what makes a suite fail one run in
#: three and pass the rest. Measured 2026-10-18: this test file's own neighbour
#: asserted `notes[0]` / `notes[1]` against `ORDER BY created_at, trial_id` on
#: `skill_trials` -- and `_utc_now()` returns the SAME value for back-to-back
#: calls (36 of 60 consecutive pairs identical, only 16 distinct stamps in 30
#: calls, because the Windows clock ticks in ~15.6 ms). The tiebreak was then a
#: random UUID, so the assertion was a coin flip.
#:
#: The production counterpart was already fixed and documented (`consecutive_
#: failures` orders by `created_at DESC, rowid DESC` and says in its docstring
#: that `trial_id` "is wrong"). The lesson was written down, pinned in tests, and
#: still repeated in a new test -- because nothing swept the test tree.
#:
#: Keyed by file + clause rather than file:line: test files are edited far more
#: often than source, and a line-keyed list would rot into a renumbering chore.
TESTS_KNOWN = {
    (
        "tests/test_assertion_retract_determinism.py",
        "updated_at DESC, id ASC",
    ): (
        "this file STUDIES the hazard: its `_rows` helper reads back "
        "`assertions` with the production statement's own ordering, to pin that "
        "the tiebreak is defensive rather than live."
    ),
    (
        "tests/test_skill_name_uniqueness_invariant.py",
        "created_at, capability_id",
    ): (
        "this file STUDIES the hazard: the find-by-name lookups' shape is used"
        " to demonstrate that production re-points one row per name (4 saves ->"
        " 1 row). The offender shape is the subject, not an accident."
    ),
    (
        "tests/test_skill_name_uniqueness_invariant.py",
        "created_at, capability_id LIMIT 1",
    ): (
        "same file, same deliberate study: shows the uuid deciding which row a"
        " LIMIT 1 acts on when two rows share a created_at tick."
    ),
}

#: The sweep's own module is excluded from its own test-tree pass.
#:
#: Its purpose is to CONTAIN the offender shape as data: `variants` holds four
#: spellings of it and `innocent` holds near-misses, so every hit in this file is
#: a synthetic control by construction (measured: 3 of the 6 test-tree hits are
#: here). Listing them individually would add three permanent allowlist entries
#: that say nothing. The production-side sweep still covers `core/src`.
SWEEP_SELF = "tests/test_order_by_tiebreak_sweep.py"

TIME_COL = re.compile(r"\b(created_at|updated_at|occurred_at|recorded_at|at)\b", re.I)
MONOTONIC = re.compile(r"\b(rowid|seq|sequence|insert_order|ordinal|autoincrement)\b", re.I)
IDENTITY = re.compile(r"\b([a-z_]*_?id|uuid|guid|hash|token|name|key)\b", re.I)
ORDER_BY = re.compile(r"ORDER\s+BY\s+([^\"']+)", re.I)

#: Sites that carry the shape and are known-safe, with the measured reason.
#:
#: Entries are keyed by file:line, so a concurrent edit that shifts lines makes
#: this list stale -- which the "vanished entry" assertion below catches on
#: purpose, rather than letting the list rot into fiction. Re-verify before
#: renumbering: a site that no longer appears may have been FIXED, in which case
#: renumbering it would be wrong. The trial-history query that used to be listed
#: here is exactly that case (see the note below).
KNOWN_SAFE = {
    "core/src/sora/capability/skills.py:301": "re-points one row per name",
    "core/src/sora/capability/skills.py:423": "read-only lookup, one row per name",
    # get_competence: every row is read into a list and each one is turned into a
    # dict; there is no LIMIT and no "take the first". Verified 2026-10-18 by
    # reading the consumer loop -- the ordering cannot change which rows come back
    # or what any of them reports, so a tie has nothing to decide.
    "core/src/sora/capability/skills.py:809": "full list, no limit, no single pick",
    # Renumbered 825 -> 829 on 2026-10-31: P0-3 added superseded_by to the
    # Assertion dataclass (4 lines), shifting the string node below it.
    # Renumbered 829 -> 837 on 2026-10-31: P0-3 second half added time_since/
    # time_until parameters to search_active / search_active_with_trace
    # (8 lines above). The site itself did not change: still the assertion
    # retract flow's single-row pick, same clause, same LIMIT 1.
    # Renumbered 837 -> 848 on 2026-11-02: the memory-strength slice added
    # retrieval-stats methods above it (11 lines). Same retract pick, same
    # clause, same LIMIT 1.
    # Renumbered 848 -> 862 on 2026-11-02: triggered_by_context added above
    # it (14 lines). Same retract pick, same clause, same LIMIT 1.
    # Renumbered 862 -> 869 on 2026-11-05: the memory-expand slice added a
    # trace_mode parameter to search_active / search_active_with_trace above
    # it. Same retract pick, same clause, same LIMIT 1.
    # Renumbered 869 -> 892, then 892 -> 914 on 2026-11-10: get_assertions grew
    # its docstring and reinforce_assertions gained an existence filter above it.
    # Same retract pick, same clause, same LIMIT 1.
    "core/src/sora/cognition/store.py:942": "upserts in place",
    # Renumbered 131 -> 132 on 2026-10-23: P-128 added `created_at` to this
    # SELECT (the age of an undated promise), which shifted the string node's
    # line by one. The site itself did not change: still a bounded LIST whose
    # consumer iterates the rows instead of picking one by position.
    "core/src/sora/presence/agenda.py:132": "bounded list consumed by iteration",
}
# Notes on entries that are NOT here any more, so the removals are not mistaken for
# accidental deletions:
#  - skill-trials history used to be listed as "trial history list, both keys DESC".
#    It stopped matching because its ordering became `created_at DESC, rowid DESC`;
#    rowid is monotonic with insertion, which is the safe tiebreak this sweep looks
#    for. It was FIXED, not moved.
#  - the full-list query that used to be at :793 now reports at :814 for a text
#    search but no longer matches this predicate, because the AST key is the line of
#    the string node and the surrounding code changed. Only real predicate hits are
#    listed; a key that does not appear is caught by the vanished-entry assertion.


def fold(node: ast.AST) -> str | None:
    """Fold a string expression to literal text, or None when runtime-only."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = fold(node.left), fold(node.right)
        if left is not None and right is not None:
            return left + right
    if isinstance(node, ast.JoinedStr):
        parts = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            else:
                return None
        return "".join(parts)
    return None


def _docstring_nodes(tree: ast.AST) -> set[int]:
    """Identity of every docstring node (module/class/function).

    A docstring is still an `ast.Constant`, so the predicate otherwise matches SQL
    quoted in prose. That is harmless for `core/src` (nobody documents the hazard
    there) and noisy in `tests/`, where several files quote the offending SQL in
    their module docstring to explain what they study.
    """
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            body = getattr(node, "body", [])
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                found.add(id(body[0].value))
    return found


def find_offenders(
    source: str, relpath: str = "<mem>", *, skip_docstrings: bool = False
) -> list[tuple[str, int, str]]:
    """Return (relpath, lineno, clause) for every site of the hazard shape.

    `skip_docstrings=True` ignores SQL quoted in prose. Default False keeps the
    source-tree sweep's behaviour unchanged.

    Walks EVERY node, not just the string constants. An earlier version iterated
    `isinstance(node, ast.Constant)` and folded each one, which silently missed
    the concatenated form: `"a" + "b" + "c"` nests as BinOp(BinOp(a, b), c), and
    no single Constant folds to the whole statement. The outer BinOp is the node
    that folds -- so the BinOp must be a starting point too. That is the same
    hole round 31 hit when it folded only Constant nodes.
    """
    found: list[tuple[str, int, str]] = []
    tree = ast.parse(source)
    prose = _docstring_nodes(tree) if skip_docstrings else set()
    seen: set[tuple[int, str]] = set()
    for node in ast.walk(tree):
        if not isinstance(
            node, (ast.Constant, ast.BinOp, ast.JoinedStr)
        ):
            continue
        if prose and id(node) in prose:
            continue
        folded = fold(node)
        if not folded:
            continue
        for m in ORDER_BY.finditer(folded):
            clause = m.group(1).strip()
            keys = [k.strip() for k in clause.split(",") if k.strip()]
            if len(keys) < 2 or not TIME_COL.search(keys[0]):
                continue
            tie = keys[1]
            if MONOTONIC.search(tie) or not IDENTITY.search(tie):
                continue
            key = (node.lineno, clause)
            if key in seen:
                continue
            seen.add(key)
            found.append((relpath, node.lineno, clause))
    return found


def test_the_predicate_recognises_every_offender_shape() -> None:
    """Negative control: the sweep must not pass because it sees nothing.

    Four ways the shape can be spelled. The f-string and concatenation forms are
    included because round 31 proved a literal search misses assembled SQL -- the
    same trap would make this sweep quietly useless.
    """
    variants = {
        "plain": 'q = "SELECT * FROM t WHERE x=1 ORDER BY created_at, some_id LIMIT 1"',
        "multiline": (
            'q = (\n'
            '    "SELECT * FROM t"\n'
            '    " ORDER BY updated_at DESC, thing_id ASC"\n'
            '    " LIMIT 1"\n'
            ')'
        ),
        "concatenated": (
            'q = "SELECT * FROM t ORDER BY created_at, " + "capability_id" + " LIMIT 1"'
        ),
        "fstring": 'q = f"SELECT * FROM t ORDER BY created_at, {col} LIMIT 1"',
    }
    for name, source in variants.items():
        if name == "fstring":
            # An f-string with a runtime value cannot be folded to a full clause,
            # so it is expected NOT to be detected -- recorded rather than
            # pretended. A dynamic column name is beyond a textual predicate.
            continue
        hits = find_offenders(source, name)
        assert hits, f"predicate missed the {name} form"

    # Innocent shapes must NOT be flagged, or the sweep cries wolf.
    innocent = {
        "monotonic_tiebreak": 'q = "SELECT * FROM t ORDER BY created_at, rowid LIMIT 1"',
        "no_time_key": 'q = "SELECT * FROM t ORDER BY name, capability_id LIMIT 1"',
        "single_key": 'q = "SELECT * FROM t ORDER BY created_at LIMIT 1"',
    }
    for name, source in innocent.items():
        assert not find_offenders(source, name), f"false positive on {name}"


def test_every_hazard_site_in_the_tree_is_known_and_justified() -> None:
    """Sweep the real tree; a new site must be analysed, not silently accepted."""
    unknown: list[str] = []
    seen: set[str] = set()

    for py in sorted(SRC.rglob("*.py")):
        rel = py.relative_to(REPO).as_posix()
        try:
            source = py.read_text(encoding="utf-8")
        except OSError:
            continue
        try:
            hits = find_offenders(source, rel)
        except SyntaxError:
            continue
        for relpath, lineno, _clause in hits:
            key = f"{relpath}:{lineno}"
            seen.add(key)
            if key not in KNOWN_SAFE:
                unknown.append(key)

    assert not unknown, (
        "new site(s) of the 'time order + non-monotonic tiebreak' shape:\n  "
        + "\n  ".join(sorted(unknown))
        + "\n\nAnalyse each the way rounds 34/37 did -- can two rows share the "
        "tie key, and does the statement act on the row it picks? -- then add it "
        "to KNOWN_SAFE with the measured reason."
    )

    # Also catch entries that vanished, so the list cannot rot into fiction.
    stale = sorted(set(KNOWN_SAFE) - seen)
    assert not stale, (
        "KNOWN_SAFE lists sites that no longer exist; update or remove:\n  "
        + "\n  ".join(stale)
    )


def test_no_hazard_shape_arrives_in_a_test_unanalysed() -> None:
    """Sweep `tests/` with the same predicate, for the same reason.

    A hazard in production is a product defect; the same hazard in a test is a
    flake that costs a full-suite re-run to diagnose and looks like "a random
    unrelated test failed". This round hit exactly that: a new test ordered
    `skill_trials` by `created_at, trial_id` and asserted on position, so it
    passed or failed depending on a UUID draw (measured: ~60% of consecutive
    trial pairs share a timestamp on Windows).

    The production side had already been fixed and its docstring even says the
    UUID tiebreak "is wrong" -- the lesson was written down and still repeated,
    because the sweep only looked at `core/src`.
    """
    unknown: list[str] = []
    seen: set[tuple[str, str]] = set()
    scanned: set[str] = set()

    for py in sorted(TESTS_DIR.rglob("*.py")):
        rel = py.relative_to(REPO).as_posix()
        if rel == SWEEP_SELF:
            continue
        try:
            source = py.read_text(encoding="utf-8")
        except OSError:
            continue
        scanned.add(rel)
        try:
            hits = find_offenders(source, rel, skip_docstrings=True)
        except SyntaxError:
            continue
        for relpath, _lineno, clause in hits:
            # This file's own KNOWN lists and negative-control strings are the
            # subject matter, not offenders: `find_offenders` only parses real
            # source, so the literals inside this module's dict are not hits.
            key = (relpath, clause)
            seen.add(key)
            if key not in TESTS_KNOWN:
                unknown.append(f"{relpath}: {clause}")

    assert not unknown, (
        "hazard shape(s) in the test tree ('time order + non-monotonic"
        " tiebreak'):\n  "
        + "\n  ".join(sorted(unknown))
        + "\n\nIn a test this shows up as an intermittent failure. Either order"
        " by a monotonic key (`rowid`), assert order-independently (on the set),"
        " or add the site to TESTS_KNOWN with the reason it is deliberate."
    )

    # The anti-rot check applies only to files PRESENT in this tree.
    #
    # Measured 2026-10-18: two of the three TESTS_KNOWN entries name files that
    # are untracked in-flight work. Comparing against the full list made this
    # test FAIL on a fresh checkout -- simulated by rescanning a copy of
    # `tests/` without those two files: "entries VANISHED: [all three]".
    #
    # A dormant entry is not a rotting one. If the file is here and the clause
    # moved or was fixed, that IS drift and must be reported; if the file is
    # absent, there is nothing to judge. The source-side sweep above can compare
    # against its whole list because every file it scans is tracked.
    stale = sorted(
        key for key in set(TESTS_KNOWN) - seen if key[0] in scanned
    )
    assert not stale, (
        "TESTS_KNOWN lists sites that no longer exist in files that ARE present;"
        " update or remove:\n  "
        + "\n  ".join(f"{rel}: {clause}" for rel, clause in stale)
    )


def test_the_test_sweep_actually_recognises_an_offender() -> None:
    """Negative control for the test-tree sweep.

    Without this, the sweep above passes vacuously whenever the predicate is
    broken -- and the predicate is shared, so a regression there would silence
    both sweeps at once.
    """
    offender = (
        'q = ("SELECT note FROM skill_trials WHERE capability_id = :c"'
        ' " ORDER BY created_at, trial_id")\n'
    )
    hits = find_offenders(offender, "synthetic_test.py")
    assert hits, "the test-tree sweep would have missed the shape that caused the flake"
    assert hits[0][2].strip() == "created_at, trial_id", hits
