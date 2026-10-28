"""A test must not take its expected value from the ambient clock (P-335).

Measured 2026-10-28: I wrote a gateway test that parked a message, cleared the hold,
and asserted delivery. It passed at 19:00 and failed at 23:26 -- because
`flush_deferred` reads her workday window off the wall clock. (The repo had already
defended against this: the `rig` fixture in test_deferred_reply.py pins a 24-hour
workday precisely so no test rests by accident. My test built its own life store and
bypassed that.)

Reading the clock in a test is not wrong by itself -- `datetime.now()` is fine for
building a timestamp, a path, or a cutoff, because the code under test reads the same
clock and agrees. What is wrong is using it as the EXPECTED VALUE in an assertion:
that makes the test a function of when it ran.

So this gate is narrow on purpose: an ambient clock read inside an `assert` fails here.
An INJECTED clock (`clock.now()`) is not ambient and is never flagged -- it is how a
test becomes deterministic.
"""

from __future__ import annotations

import ast
from pathlib import Path

TESTS = Path(__file__).resolve().parent

#: The one ambient read that is safe, with the reason it has to say so out loud.
ALLOWED: dict[str, tuple[int, str]] = {
    "test_verify_tree_gate.py": (
        1,
        "`time.time() + 60` as a FUTURE started_at: a relative offset, so the value"
        " only has to be in the future -- no calendar can make it wrong",
    ),
}

_AMBIENT_MODULES = frozenset({"datetime", "date", "time"})
_AMBIENT_SUFFIXES = frozenset({"now", "today", "utcnow"})


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""


def _ambient_calls(node: ast.AST) -> int:
    """`datetime.now()`, `date.today()`, `dt.datetime.now()`, `time.time()`."""

    count = 0
    for sub in ast.walk(node):
        if not isinstance(sub, ast.Call):
            continue
        parts = _dotted(sub.func).split(".")
        if len(parts) < 2:
            continue
        receiver, name = parts[-2], parts[-1]
        if (receiver in _AMBIENT_MODULES and name in _AMBIENT_SUFFIXES) or (
            receiver == "time" and name == "time"
        ):
            count += 1
    return count


def test_no_assertion_takes_its_expected_value_from_the_wall_clock() -> None:
    """A test whose expectation is `now()` is green only during its author's hours."""

    found: dict[str, int] = {}
    for path in sorted(TESTS.glob("test_*.py")):
        if path.name == Path(__file__).name:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        hits = sum(
            _ambient_calls(node)
            for node in ast.walk(tree)
            if isinstance(node, ast.Assert)
        )
        if hits:
            found[path.name] = hits

    for name, count in sorted(found.items()):
        expected, reason = ALLOWED.get(name, (0, ""))
        assert count == expected, (
            f"{name} reads the ambient clock inside an assertion ({count}x, allow-list"
            f" says {expected}). An expected value taken from now() makes the test a"
            f" function of when it ran. Inject a clock instead, or add a reviewed"
            f" allow-list entry with the reason it cannot depend on the run time."
            f" {reason}".rstrip()
        )

    stale = sorted(set(ALLOWED) - set(found))
    assert not stale, f"these entries no longer read the clock in an assertion: {stale}"
