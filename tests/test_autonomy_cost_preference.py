"""Autonomy picks the free kind first (§15's second failure mode, §9 Routine).

goals-life §15 lists 「用户不在线时大量调用模型制造生活」 as a failure mode
to avoid. The spend is bounded -- 20 requests / 8k output tokens a day by
default -- so this was never unbounded. What was wrong is the ORDER:
``PREFERRED_KINDS`` used to lead with the two paid kinds, so with a model
configured every idle tick reached for a paid call while a purely local pass
sat last in the queue, able to cover the same project for free.

That ordering is the entire contract here, so it is pinned two ways: the
selection table, cell by cell, and structurally -- the kind that leads must be
an executor whose ``run`` does not touch a model port. Wiring a model into the
local kind without reordering turns the second pin red, which is the moment
the "free first" claim would quietly stop being true.
"""

from __future__ import annotations

import ast
import inspect

import pytest

from sora.application.activity_autonomy import PREFERRED_KINDS, _pick_kind
from sora.application.activity_kinds import ARTIFACT_KIND_FOR_ACTIVITY
from sora.application.activity_modes import MODEL_REACH_MARKERS, mode_for


class _Steps:
    """Stands in for ActivityStepService with a chosen executor set."""

    def __init__(self, kinds: set[str]) -> None:
        self._kinds = set(kinds)

    def available_kinds(self) -> set[str]:
        return set(self._kinds)


# The probe readings this slice started from, kept verbatim so the change is
# legible as a change.
CHOICE_TABLE = [
    ({"memory_curation"}, "offline Core", "memory_curation", False),
    ({"memory_curation", "story"}, "model configured", "memory_curation", False),
    ({"memory_curation", "story", "reading"}, "all three", "memory_curation", False),
    ({"story", "reading"}, "no local executor", "story", True),
    (set(), "nothing registered", None, False),
]


@pytest.mark.parametrize(
    "registered,_label,expected,spends",
    CHOICE_TABLE,
    ids=[row[1] for row in CHOICE_TABLE],
)
def test_the_selection_table(registered: set[str], _label: str, expected, spends) -> None:
    """Every registration shape maps to one kind, and the spend is predictable."""
    chosen = _pick_kind(_Steps(registered))
    assert chosen == expected
    # A free pick is the whole point: assert it as a fact about the mode, not
    # as a restatement of the expectation.
    if spends and chosen is not None:
        assert mode_for(chosen) == "cognitive"
    else:
        assert chosen is None or mode_for(chosen) != "cognitive"


def test_the_leading_kind_is_the_free_one() -> None:
    assert PREFERRED_KINDS[0] == "memory_curation"


def test_every_preferred_kind_is_declared_elsewhere() -> None:
    """No entry may appear here without an artifact kind and a mode."""
    for kind in PREFERRED_KINDS:
        assert kind in ARTIFACT_KIND_FOR_ACTIVITY, kind
        assert mode_for(kind), kind


def test_the_leading_kind_really_is_free() -> None:
    """The structural pin.

    The order and "who spends money" are the same claim stated twice. If a
    model is ever wired into the local kind, the cheap-first order stops being
    true and this goes red rather than the read face quietly spending.
    """
    from sora.application.activity_execution import LocalCurationExecutor

    source = inspect.getsource(LocalCurationExecutor)
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "LocalCurationExecutor":
            for item in node.body:
                if (
                    isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and item.name == "run"
                ):
                    body = ast.get_source_segment(source, item) or ""
                    for marker in MODEL_REACH_MARKERS:
                        assert marker not in body, (
                            f"{PREFERRED_KINDS[0]!r} leads the preference order, "
                            f"so it must stay free -- but its run now touches "
                            f"{marker!r}"
                        )
                    return
    pytest.fail("LocalCurationExecutor.run not found")


def test_paid_kinds_are_still_reachable() -> None:
    """Cheap-first is a default, not a prohibition.

    §9 gives her creative work of her own; removing the paid kinds from the
    rotation would delete that, and this file must not quietly become the test
    that says otherwise.
    """
    assert {"story", "reading"} <= set(PREFERRED_KINDS)
    # With the local kind absent, a paid kind is still chosen.
    assert _pick_kind(_Steps({"reading"})) == "reading"
