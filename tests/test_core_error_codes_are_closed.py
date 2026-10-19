"""Core's IPC error-code vocabulary must stay a CLOSED set.

WHY THIS EXISTS
---------------
The shell maps codes to Chinese sentences (`shell/src/lib/coreErrorText.ts`) and
`test_core_error_text_covers_codes.py` cross-checks that table against the codes Core
actually emits. That cross-check is only sound while the emitted set is finite: a
dynamically built code (`make_error(kind + "_error", ...)`) would be invisible to the
static scan, so a new code could reach a Chinese user as the generic fallback while the
coverage test stayed green.

HISTORY (a wrong premise worth keeping)
---------------------------------------
2026-10-18 recorded "34 dynamically constructed codes are outside the coverage check".
Measured 2026-10-19 with an AST walk over `core/src/sora`: **209 `make_error` call
sites, 209 literal codes, 0 dynamic codes**. The 34 expressions were the SECOND argument
(the message/diagnosis), which is expected to be dynamic and is not part of the code
vocabulary. So the gap was never "34 dynamic codes"; the real gap was scope:
the handler-only scan missed three codes emitted from `ipc/server.py`
(`bad_request`, `unauthorized`, `unsupported_protocol`). Both are fixed now --
the scan covers the whole package and this fence keeps the vocabulary literal.

If a genuinely dynamic code is needed later, add a closed constant table and update both
this fence and the shell map; do not pass an expression.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "core" / "src" / "sora"


def _make_error_calls(tree: ast.AST) -> list[ast.Call]:
    calls: list[ast.Call] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        if name == "make_error" and node.args:
            calls.append(node)
    return calls


def _dynamic_code_sites(source: str) -> list[tuple[int, str]]:
    """`make_error(<non-literal>, ...)` sites as (line, rendered first argument)."""
    tree = ast.parse(source)
    found: list[tuple[int, str]] = []
    for call in _make_error_calls(tree):
        first = call.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            continue
        found.append((call.lineno, ast.unparse(first)))
    return found


def test_the_fence_flags_a_dynamic_code() -> None:
    """Guard the guard: a scanner that never matches would pass the real tree forever."""
    sample = """
make_error("literal_code", "ok")
make_error(code_var, "computed")
make_error(prefix + "_error", "computed")
"""
    assert [line for line, _ in _dynamic_code_sites(sample)] == [3, 4]


def test_every_make_error_code_in_core_is_a_string_literal() -> None:
    files = sorted(SRC.rglob("*.py"))
    assert len(files) > 100, f"only {len(files)} modules scanned -- wrong root?"
    total = 0
    offenders: list[str] = []
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for call in _make_error_calls(tree):
            total += 1
            first = call.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                continue
            offenders.append(f"{path.relative_to(SRC)}:{call.lineno}: {ast.unparse(first)}")
    # A tiny count means the scan stopped seeing the real call sites (the defect the
    # sibling coverage test's own guard exists for).
    assert total > 150, f"only {total} make_error calls found; the scan is not reading Core"
    assert not offenders, (
        "make_error codes must be literals so the shell's Chinese map can be "
        "cross-checked statically; a dynamic code would reach users as the generic "
        "fallback with no test failing:\n" + "\n".join(offenders)
    )
