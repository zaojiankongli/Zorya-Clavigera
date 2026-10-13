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

Two of §6's four values are axes rather than alternatives:

- ``cognitive`` / ``tool_backed`` answer **how** the work was done, and are
  read off the executor that will run it;
- ``shared`` answers **who took part**, and is read off
  ``shared_projects.owner`` through the step's ``project_id``.

§6 prints all four in one block, which is layout rather than a claim that
they exclude one another: a step on a joint project that calls a model is
both ``shared`` and ``cognitive``. The read face therefore publishes ``mode``
(who) beside ``cost`` (how), so adding one value never swallowed another.

``virtual`` — resting, spacing out: a narrative state that must not claim
external results — is the one value left unreturned. Nothing produces such an
activity today, and the point of "不声称外部成果" is that it produces no
artifact; a step with no artifact is either a failure or something else.
Building it means a step that legitimately produces nothing, which is a
different piece of work.

``ACTIVITY_MODES`` minus ``SUPPORTED_MODES`` is the coverage gap, stated.
"""

from __future__ import annotations

# §6's vocabulary, verbatim. The closed set is the contract even where this
# module can only return part of it.
ACTIVITY_MODES = frozenset({"virtual", "cognitive", "tool_backed", "shared"})

# What this module can currently decide, and why:
#   shared       - the step's project is a shared one, so a user's contribution
#                  is in it (§6: 「等待或包含用户贡献」). Derived from
#                  ``shared_projects.owner`` through the step's project_id, so
#                  it is a fact on the ledger rather than a label.
#   cognitive     - the executor reaches a model port, so §6's "实际调用模型
#                   才推进" holds for it by construction.
#   tool_backed   - everything else. §6 pairs it with "需要真实工具结果";
#                   the only current non-model executor is a purely local
#                   pass, so the honest reading is "no model involved" rather
#                   than "called a tool". Kept as the spec words it, with the
#                   gap noted here and in the slice spec rather than by
#                                     renaming the enum behind the reader.
#   virtual      - no activity kind produces it yet.
SUPPORTED_MODES = frozenset({"shared", "cognitive", "tool_backed"})

# activity_kind -> mode, by HOW the work is done. The second axis: `shared`
# answers WHO took part, and is resolved by project owner in
# :func:`mode_for` below. §6 lists all four in one block, which is layout, not
# a claim that they are mutually exclusive -- and they are not: a step on a
# shared project that calls a model is both `shared` and `cognitive`, and the
# read face carries `mode` (who) beside `cost` (how) so neither is lost.
MODE_FOR_ACTIVITY: dict[str, str] = {
    "memory_curation": "tool_backed",
    "story": "cognitive",
    "reading": "cognitive",
}

# `shared_projects.owner` values (shared_project.normalize_owner). ``shared``
# is the joint one; ``companion`` is hers alone, and autonomy already refuses
# to advance those unprompted (activity_autonomy.only_companion_projects).
SHARED_PROJECT_OWNER = "shared"

# The property that decides `cognitive`, named so the structural test can
# assert against the same vocabulary the code reasons in.
MODEL_REACH_MARKERS = ("_model", ".stream(")


class UnknownActivityModeError(ValueError):
    """An activity kind with no declared mode.

    Raised rather than defaulted: a default here would put exactly the lie
    this module exists to avoid into the read face.
    """


def mode_for_activity(activity_kind: str) -> str:
    """HOW the work is done, from the executor's own nature.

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


def mode_for(activity_kind: str, *, project_owner: str | None = None) -> str:
    """§6's mode for a step, across both axes.

    ``shared`` is decided first and wins: a step on a joint project has the
    user's contribution in it, and that is the fact a reader (or a diary) needs
    before anything about cost. The "how" is still available, and is published
    beside this as ``cost`` by the read face -- otherwise adding ``shared``
    would have quietly swallowed the model/local distinction.

    ``project_owner`` is the step's ``shared_projects.owner``. ``None`` (not
    resolvable) falls back to the how-axis rather than guessing, so a read that
    cannot see the project still answers something true about the executor.

    The kind is validated **even when the owner already decided the answer**.
    Short-circuiting on ``shared`` would let an unregistered kind read as a
    perfectly ordinary joint step, which is the same silent-default this
    module exists to refuse -- just with a friendlier-looking value.
    """
    cost = mode_for_activity(activity_kind)
    if project_owner == SHARED_PROJECT_OWNER:
        return "shared"
    return cost