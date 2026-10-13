"""§6's activity mode, derived rather than stored (goals-life §6).

§6 declares ``mode: virtual / cognitive / tool_backed / shared`` and §16
makes it a first-version deliverable. Until now the axis did not exist at
all: ``activity_steps`` has no column for it, and every ``mode`` in the
source tree belongs to something else (vault convenience/privacy, copresence
focus, Pydantic's ``model_dump``).

The interesting decision is why this is a **function** and not a column.

§6 defines ``cognitive`` as 「实际调用模型才推进」 -- *progress requires an
actual model call*. Whether a step reaches a model is not a fact a caller
gets to assert; it is a property of the executor that will run. A column
would rot the first time someone changed an executor without remembering the
column, and it would rot silently: the row would keep claiming ``cognitive``
for a step that no longer calls anything. A field that can lie is worse than
no field, which is the same argument ``activity_outcome`` makes about not
naming a result class nobody can check.

So the mode is read off the registered executors. The test asserts the two
agree, structurally (does ``run`` touch the model port?), so adding a model
to an executor without updating this table turns the suite red instead of
quietly mislabelling steps.

Two of §6's four values have no corresponding activity kind yet:

- ``virtual`` — resting, spacing out: a narrative state that must not claim
  external results. No such activity kind exists;
- ``shared`` — waiting on, or containing, the user's contribution. The
  *next_step* side of that exists (``project_next_steps.waiting_on``, §10)
  but it is not an activity.

They are declared because §6's closed set is the contract, and left
unreturned because returning a mode nothing produces would be the exact
"wired-looking, does nothing" shape the rest of this work keeps removing.
``ACTIVITY_MODES`` minus ``SUPPORTED_MODES`` is that coverage gap, stated.
"""

from __future__ import annotations

# §6's vocabulary, verbatim. The closed set is the contract even where this
# module can only return part of it.
ACTIVITY_MODES = frozenset({"virtual", "cognitive", "tool_backed", "shared"})

# What this module can currently decide, and why:
#   cognitive     - the executor reaches a model port, so §6's "实际调用模型
#                   才推进" holds for it by construction.
#   tool_backed   - everything else. §6 pairs it with "需要真实工具结果";
#                   the only current non-model executor is a purely local
#                   pass, so the honest reading is "no model involved" rather
#                   than "called a tool". Kept as the spec words it, with the
#                   gap noted here and in the slice spec rather than by
#                                     renaming the enum behind the reader.
#   virtual /
#   shared        - no activity kind produces them yet.
SUPPORTED_MODES = frozenset({"cognitive", "tool_backed"})

# activity_kind -> mode. The same explicit allow-list shape as
# ``activity_kinds.ARTIFACT_KIND_FOR_ACTIVITY``, and for the same reason: an
# unregistered kind is refused rather than defaulted, so a new executor has
# to say what kind of work it is instead of inheriting a label.
MODE_FOR_ACTIVITY: dict[str, str] = {
    "memory_curation": "tool_backed",
    "story": "cognitive",
    "reading": "cognitive",
}

# The property that decides `cognitive`, named so the structural test can
# assert against the same vocabulary the code reasons in.
MODEL_REACH_MARKERS = ("_model", ".stream(")


class UnknownActivityModeError(ValueError):
    """An activity kind with no declared mode.

    Raised rather than defaulted: a default here would put exactly the lie
    this module exists to avoid into the read face.
    """


def mode_for(activity_kind: str) -> str:
    """§6's mode for ``activity_kind``.

    Raises :class:`UnknownActivityModeError` for a kind nobody declared; the
    caller turns that into a step refusal.
    """
    try:
        mode = MODE_FOR_ACTIVITY[activity_kind]
    except KeyError:
        raise UnknownActivityModeError(
            f"no activity mode declared for activity kind: {activity_kind}"
        ) from None
    if mode not in SUPPORTED_MODES:  # pragma: no cover - guards a bad table edit
        raise UnknownActivityModeError(
            f"declared mode for {activity_kind} is not currently decidable: {mode}"
        )
    return mode