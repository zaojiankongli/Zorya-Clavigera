"""Every startup REFUSAL must reach the operator as a sentence, not a stack.

The shell never reads Core's log. The Rust supervisor reports only the last
`CORE_TAIL_LINES` (=12) lines of Core's output as `core_status.error`, and the shell
renders that string verbatim.

Measured 2026-10-18 on real boots, after which one of the three handlers was fixed
and the other two were assumed fine:

    EncryptedDatabaseWithoutKeyError : 6/12 lines were stack frames   (fixed then)
    PlaintextDatabaseWithKeyError    : 10/12 lines were stack frames  (fixed now)
    SchemaTooNewError                : 9/12 lines were stack frames, and its
                                       handler's sentence -- including
                                       "Nothing was written" -- was ENTIRELY
                                       outside the window                (fixed now)

U9 added a FOURTH refusal of the same family, measured by
`core/scripts/probe_key_source_conflict.py`: a page key is configured, the file is
encrypted, and that key does not open it. Before the fix the whole boot output was
112 lines ending in 36 stack frames whose last line was `file is not a database` --
naming neither the cause nor the fact that two key sources exist. See
`docs/compose/spec/key-source-conflict-20261019.md`.

For the schema refusal that loss is the worst of the three: "your data is intact" is
exactly what a user needs when a build refuses their database. All of them now log
the sentence and exit WITHOUT a traceback, so the window carries the sentence alone.

These tests read app.py statically because the alternative -- spawning Core three
times and inspecting tails -- is a slow integration test for a property that is
plainly visible in the source once you know what to look for.
"""

from __future__ import annotations

import pathlib
import re

import pytest

APP = pathlib.Path(__file__).resolve().parents[1] / "core" / "src" / "sora" / "app.py"

#: handler name -> a phrase the handler's log sentence must contain
REFUSALS = {
    "PlaintextDatabaseWithKeyError": "Nothing was modified",
    "EncryptedDatabaseWithoutKeyError": "no page key is available",
    "DatabaseKeyRejectedError": "Nothing was modified",
    "SchemaTooNewError": "Nothing was written",
}


@pytest.fixture(scope="module")
def app_source() -> str:
    return APP.read_text(encoding="utf-8")


@pytest.mark.parametrize("handler", sorted(REFUSALS))
def test_the_refusal_logs_a_sentence(app_source: str, handler: str) -> None:
    """Each handler must WRITE the explanation; the traceback is not the message."""
    assert f"except {handler}" in app_source, f"{handler} lost its handler"
    block = _block(app_source, handler)
    assert "logger.error(" in block, f"{handler} must say it in the log"
    phrase = REFUSALS[handler]
    assert phrase in block, (
        f"{handler}'s sentence must contain {phrase!r} -- that is the part the user "
        "acts on (or relaxes on, for the two that promise the data is untouched)"
    )


@pytest.mark.parametrize("handler", sorted(REFUSALS))
def test_the_refusal_exits_without_a_traceback(app_source: str, handler: str) -> None:
    """The clean exit is what keeps the sentence inside the 12-line window.

    A bare `raise` re-introduces the measured problem: the window fills with stack
    frames and the sentence falls outside it, so the shell's banner says nothing
    useful. Guarding on `raise SystemExit` rather than "some raise" is deliberate --
    the earlier assertion accepted any `raise` and therefore could not tell the
    fixed shape from the broken one.
    """
    block = _block(app_source, handler)
    assert re.search(r"raise SystemExit\(1\)(?:\s+from None)?", block), (
        f"{handler} must exit nonzero WITHOUT a traceback; a bare raise puts stack "
        "frames in front of the sentence and the shell shows those instead"
    )


def test_the_three_refusals_are_treated_the_same_way(app_source: str) -> None:
    """Negative control for drift: one fixed, two left alone, is how this started.

    When only the first handler was cleaned up, the other two kept the buried shape
    and nobody noticed until the tails were measured. This asserts the three stay
    consistent, so a future edit cannot quietly revert just one.
    """
    shapes = {}
    for handler in REFUSALS:
        block = _block(app_source, handler)
        shapes[handler] = bool(re.search(r"raise SystemExit\(1\)", block))
    assert all(shapes.values()), (
        "these refusal handlers disagree about how they exit; one of them will bury "
        f"its explanation again: {shapes}"
    )


def _block(source: str, handler: str) -> str:
    """The body of one except-clause, up to the next clause at the same depth."""
    after = source.split(f"except {handler}", 1)[1]
    # The handler ends at the next `    except `, `    try:` or a dedent to 4 spaces.
    for marker in ("\n    except ", "\n    try:", "\n    await ", "\n    return "):
        idx = after.find(marker)
        if idx != -1:
            after = after[:idx]
    return after
