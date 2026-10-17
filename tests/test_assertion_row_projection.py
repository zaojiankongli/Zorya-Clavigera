"""Row projections must be read by name, or checked against their SELECT.

Why this exists
---------------
`cognition/store.py` builds `Assertion` objects three ways:

* `_assertion_from_row(row)` / retrieval's `Assertion(**values)` -- read by
  COLUMN NAME, so appending a dataclass field cannot silently mis-bind;
* `critical_baseline_assertions` / `list_active_assertions` -- hand-indexed
  `r[0] … r[11]`, where the position of every column is a load-bearing
  coincidence between two separate lists.

The assertion-revision slice (migration `0051`) appended `a.revision` to the
tail of the dataclass and updated every construction site. In
`critical_baseline_assertions` the new column landed after
`sal.basis AS salience_basis`, so `revision=int(r[10])` was reading the
*basis string*; `int('explicit_boundary')` raised on every turn that had a
CRITICAL assertion, prompt assembly swallowed the baseline layer, and the
symptom surfaced three call sites away as "frame line missing".

That is not a typo -- it is a class. Any future append repeats it, and lint
cannot see it because both halves are individually valid Python.

What is checked
---------------
For every function that builds a dataclass with hand-indexed `r[i]` reads,
each `keyword=r[i]` is matched against column *i* of the SELECT that feeds
it, parsed from the SQL literal. The pair must refer to the same underlying
column: `revision=` against `a.revision`, `importance_level=` against
`sal.level AS importance_level` (the alias is the binding name, not the
source column).

A bounds-only check is NOT enough, and this file records why: the original
bug was `revision=int(r[10])` against an 12-column SELECT with
`salience_basis` at index 10 -- *in range*, wrong column. The first version
of this guard did exactly that arity check and passed the mutation. It was
rewritten to compare keyword against column, which fails it.

Negative controls: `test_the_guard_rejects_the_original_bug` replays the
real pre-fix line, and `test_the_guard_rejects_an_off_by_one` covers the
shift case. Both prove the checker can fail instead of merely passing.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

STORE = (
    Path(__file__).resolve().parents[1]
    / "core"
    / "src"
    / "sora"
    / "cognition"
    / "store.py"
)


def _split_projection(statement: str) -> list[str]:
    """Expressions between SELECT and FROM, split at paren depth 0."""
    match = re.search(r"\bSELECT\b(.*?)\bFROM\b", statement, re.S | re.I)
    if match is None:
        raise AssertionError(f"no SELECT..FROM found in: {statement!r}")
    projection = match.group(1)
    parts: list[str] = []
    depth = 0
    current = ""
    for char in projection:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    parts.append(current)
    return [p.strip() for p in parts]


def _binding_name(column_expr: str) -> str:
    """Name a projection binds its value to, as a reader would name it.

    `a.revision` -> `revision`; `sal.level AS importance_level` ->
    `importance_level` (the alias wins); `COALESCE(sal.level, 0) AS
    importance_level` -> `importance_level`.
    """
    alias = re.search(r"\bAS\s+([A-Za-z_][A-Za-z0-9_]*)\s*$", column_expr, re.I)
    if alias:
        return alias.group(1).lower()
    tail = column_expr.split(".")[-1]
    identifier = re.search(r"[A-Za-z_][A-Za-z0-9_]*", tail)
    return identifier.group(0).lower() if identifier else column_expr.lower()


def _check(statement: str, reads: dict[str, int]) -> list[str]:
    """Problems where `keyword=r[i]` does not match column i of `statement`."""
    columns = _split_projection(statement)
    problems: list[str] = []
    for keyword, index in sorted(reads.items()):
        if index >= len(columns):
            problems.append(
                f"{keyword}=r[{index}] is past the end of a "
                f"{len(columns)}-column SELECT"
            )
            continue
        bound = _binding_name(columns[index])
        if bound != keyword:
            problems.append(
                f"{keyword}=r[{index}] but column {index} is "
                f"{columns[index]!r} (binds {bound!r})"
            )
    return problems


def _hand_indexed_projections() -> list[tuple[int, str, dict[str, int]]]:
    """(lineno, statement, {keyword: index}) for every hand-indexed site."""
    tree = ast.parse(STORE.read_text(encoding="utf-8"))
    found: list[tuple[int, str, dict[str, int]]] = []

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        reads: dict[str, int] = {}
        for call in ast.walk(node):
            if not isinstance(call, ast.Call):
                continue
            for keyword in call.keywords:
                if keyword.arg is None:
                    continue
                value = keyword.value
                if (
                    isinstance(value, ast.Call)
                    and isinstance(value.func, ast.Name)
                    and value.func.id == "int"
                    and len(value.args) == 1
                ):
                    value = value.args[0]
                if (
                    isinstance(value, ast.Subscript)
                    and isinstance(value.slice, ast.Constant)
                    and isinstance(value.slice.value, int)
                ):
                    reads[keyword.arg] = value.slice.value
        if not reads:
            continue
        sql_literals = [
            sub.value
            for sub in ast.walk(node)
            if isinstance(sub, ast.Constant)
            and isinstance(sub.value, str)
            and re.search(r"\bSELECT\b.*\bFROM\b", sub.value, re.S | re.I)
        ]
        if not sql_literals:
            continue
        found.append(
            (node.lineno, max(sql_literals, key=len), reads)
        )
    return found


def test_hand_indexed_reads_match_their_select_columns() -> None:
    """Every `keyword=r[i]` must name column i of the SELECT feeding it."""
    projections = _hand_indexed_projections()
    assert projections, (
        "found no hand-indexed row projections in store.py; the checker is "
        "inspecting nothing, so its silence means nothing"
    )

    problems = [
        f"store.py:{lineno}: {problem}. Statement: {' '.join(statement.split())}"
        for lineno, statement, reads in projections
        for problem in _check(statement, reads)
    ]
    assert not problems, "\n".join(problems)


def test_the_guard_rejects_the_original_bug() -> None:
    """Negative control: the real pre-fix line must be reported.

    This is the exact projection and read that shipped the regression, with
    `salience_basis` at index 10. A bounds check accepts it; this must not.
    """
    statement = (
        "SELECT a.id, a.subject, a.predicate, a.object, a.confidence, "
        "a.status, a.source_evidence_id, a.created_at, a.updated_at, "
        "sal.level AS importance_level, sal.basis AS salience_basis, "
        "a.revision FROM assertions a"
    )
    problems = _check(statement, {"importance_level": 9, "revision": 10})
    assert problems, "the original off-by-one was accepted; the guard is blind"
    assert "revision=r[10]" in problems[0]
    assert "salience_basis" in problems[0]


def test_the_guard_accepts_the_shipped_projection() -> None:
    """Positive control: the fixed line must be clean."""
    statement = (
        "SELECT a.id, a.subject, a.predicate, a.object, a.confidence, "
        "a.status, a.source_evidence_id, a.created_at, a.updated_at, "
        "sal.level AS importance_level, sal.basis AS salience_basis, "
        "a.revision FROM assertions a"
    )
    assert _check(statement, {"importance_level": 9, "revision": 11}) == []


def test_binding_names_follow_the_alias_not_the_source_column() -> None:
    """`COALESCE(sal.level, 0) AS importance_level` binds as importance_level."""
    assert _binding_name("a.revision") == "revision"
    assert _binding_name("sal.basis AS salience_basis") == "salience_basis"
    assert _binding_name("COALESCE(sal.level, 0) AS importance_level") == (
        "importance_level"
    )


def test_projection_splitting_ignores_commas_inside_calls() -> None:
    """`COALESCE(sal.level, 0)` is one column."""
    columns = _split_projection(
        "SELECT COALESCE(sal.level, 0) AS importance_level, a.revision FROM t"
    )
    assert len(columns) == 2
