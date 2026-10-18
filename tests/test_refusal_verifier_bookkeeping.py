"""The refusal verifier's JUDGEMENT logic must be guarded, not just its runs.

`core/scripts/verify_refusals_reach_the_operator.py` boots real Core processes, so it
is an on-demand verification rather than part of the suite. But its *bookkeeping* can
still be wrong in a way that silently turns it into decoration -- and it was:

  the port scenario originally had NO entry in REQUIRED, so it passed on
  "nonzero exit + not mostly stack frames" while proving nothing about whether the
  output explains anything. A vacuous pass; the check looked green either way.

These tests import the script and assert the structural properties that make its
verdicts meaningful. They are fast (no Core is started) and they run in the suite, so
the cheap half of the verification is enforced continuously while the expensive half
stays available on demand.
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys

import pytest

SCRIPT = (
    pathlib.Path(__file__).resolve().parents[1]
    / "core" / "scripts" / "verify_refusals_reach_the_operator.py"
)


@pytest.fixture(scope="module")
def verifier():
    """Import the script as a module (it guards its main() behind __main__)."""
    spec = importlib.util.spec_from_file_location("_refusal_verifier", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["_refusal_verifier"] = module
    spec.loader.exec_module(module)
    return module


def test_every_scenario_declares_the_phrase_its_verdict_depends_on(verifier) -> None:
    """The exact hole that made this script pass vacuously once.

    A scenario without a required phrase can only fail on "exit 0" or "mostly stack
    frames" -- neither of which says the output explains the failure. Requiring the
    mapping makes a silent, meaningless pass impossible.
    """
    labels = [label for label, _fn in verifier.SCENARIOS]
    assert labels, "no scenarios declared"
    missing = [label for label in labels if label not in verifier.REQUIRED]
    assert not missing, (
        "these scenarios have no required phrase, so their checks cannot prove the "
        f"output explains anything: {missing}"
    )


def test_no_required_phrase_is_orphaned_from_a_scenario(verifier) -> None:
    """A leftover entry would look like coverage for a scenario that no longer runs."""
    labels = {label for label, _fn in verifier.SCENARIOS}
    orphans = sorted(set(verifier.REQUIRED) - labels)
    assert not orphans, (
        f"REQUIRED names scenarios that are not in SCENARIOS: {orphans} -- either "
        "the scenario was removed (drop the entry) or renamed (update it)"
    )


def test_each_required_phrase_is_non_empty(verifier) -> None:
    """An empty phrase would match every window and pass unconditionally."""
    for label, phrases in verifier.REQUIRED.items():
        assert phrases, f"{label} declares an empty phrase tuple"
        for phrase in phrases:
            assert phrase.strip(), f"{label} declares a blank phrase"


def test_the_window_helper_takes_the_tail_not_the_head(verifier) -> None:
    """The shell sees the END of Core's output; a head-based window would be wrong.

    Negative control: a helper that sliced the wrong end would still "work" on
    short inputs, so this pins the direction explicitly.
    """
    lines = [f"line-{i}" for i in range(30)]
    got = verifier.window(lines, 3)
    assert got.splitlines() == ["line-27", "line-28", "line-29"], got


def test_the_stack_share_counts_frames_and_not_ordinary_lines(verifier) -> None:
    """If this counted everything, every window would look like a stack and the
    'mostly stack frames' verdict would fire on healthy output -- or, if it counted
    nothing, a buried explanation would look fine. Both directions are checked."""
    with_frames = [
        "2026-01-01 INFO sora starting",
        '  File "x.py", line 1, in <module>',
        "    raise Foo()",
        "sora.store.db.FooError: the explanation",
    ]
    frames, kept = verifier.stack_share(with_frames, 12)
    assert kept == 4
    assert frames == 2, f"expected the File/raise lines only, counted {frames}"

    healthy = [
        "2026-01-01 INFO sora starting",
        "2026-01-01 ERROR sora refusing to start: nothing was modified",
    ]
    frames2, kept2 = verifier.stack_share(healthy, 12)
    assert frames2 == 0, f"ordinary output must not look like a stack: {frames2}"
