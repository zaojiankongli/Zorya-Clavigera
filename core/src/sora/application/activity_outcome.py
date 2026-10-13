"""Activity outcome classification (goals-life §12).

§12 asks that every activity result carry a class, out of seven:

    artifact_created, knowledge_candidate, question_opened, goal_progress,
    goal_completed, blocked, no_meaningful_progress

and that "结果进入 Evidence，再由 Memory/Appraisal 处理".

This module implements the FIRST half only, as a **read**: it classifies what
the executor already durably recorded. It writes nothing, adds no column, and
does not touch ``activity_attempts.phase``.

Why it is a read and not a new state:

- ``phase`` and the outcome class are **orthogonal**. ``phase`` answers "did
  the attempt terminate, and how" -- and the partial unique index
  ``ux_activity_attempts_live`` depends on its exact values to guarantee one
  live attempt per step. Folding a class into that column would put two
  questions in one column and put the index at risk.
- The executor already gets "did it work" right (``_succeed`` writes the
  artifact in the same transaction as the project revision; ``_fail_in_conn``
  writes the terminal phase from ``PHASE_FOR_REASON``). What is missing is
  only the naming of *what kind* of result this was.

The second half of §12 -- feeding Memory/Appraisal -- is deliberately NOT
here. ``cognition/sources.py``'s ``SOURCE_PROPAGATION_RULES`` is the A1
boundary: wiring a brand-new class into the retrieval hot path before a
single real reading of it exists would trade a measured budget
(``context_recall == 1.0`` under the stress profile) for an unmeasured one.

Three of the seven classes cannot be decided here for a reason worth stating
plainly: the ledger has no wire from an attempt to a goal or a question
(``UNLINKED_KINDS``). That is a missing BRIDGE, not a missing consumer, and
the difference decides what the next piece of work has to be. Only
``knowledge_candidate`` is genuinely waiting for a consumer.

Read failures raise. They never return a class: "I could not tell" and
"nothing was produced" are different claims, and only one of them is true
when the answer is unknown.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from sora.application.activity_execution import NON_TERMINAL_PHASES

# §12's closed set. Declared in full because it is the CONTRACT; see
# ``UNCLASSIFIED_SUPPORTED`` for which members this module can currently
# decide. Shrinking the frozenset to what happens to be implementable would
# quietly rewrite the spec, and the next slice would have to re-argue whether
# e.g. ``goal_progress`` belongs at all.
OUTCOME_KINDS = frozenset(
    {
        "artifact_created",
        "knowledge_candidate",
        "question_opened",
        "goal_progress",
        "goal_completed",
        "blocked",
        "no_meaningful_progress",
    }
)

# The four this module cannot currently decide -- but for TWO DIFFERENT
# REASONS, and conflating them sends the next reader down the wrong path.
#
# ``UNLINKED_KINDS``: the ledger has no wire between an activity attempt and
# the thing the class names. ``activity_steps`` carries no ``goal_id`` and no
# question reference, so a successful attempt cannot be shown to have advanced
# a goal or opened a question no matter who reads it. Wiring a consumer would
# not help; a BRIDGE has to exist first. (The ``life_activities`` table has a
# ``goal_id`` and has never been read or written by anything -- it is the
# unbuilt bridge, asserted in tests/test_outcome_decidability.py.)
#
# ``PENDING_CONSUMER_KINDS``: the wire exists (evidence_events) and only the
# extractor is missing. Connecting it is the whole remaining job.
#
# Both sets are reported on every read, separately, so "nobody reads this
# yet" is never mistaken for "this is not answerable yet".
UNLINKED_KINDS = frozenset({"question_opened", "goal_progress", "goal_completed"})

PENDING_CONSUMER_KINDS = frozenset({"knowledge_candidate"})

# The subset this module can decide from durably recorded facts.
UNCLASSIFIED_SUPPORTED = frozenset(OUTCOME_KINDS - UNLINKED_KINDS - PENDING_CONSUMER_KINDS)

# Reasons that mean "an external constraint stopped this", not "it did not
# work". These are the same reasons ``PHASE_FOR_REASON`` routes to
# ``cancelled``/``interrupted``, minus the ones that are genuinely a fault:
#
#   * ``cancelled`` / ``foreground_preempted`` -- the user said stop, or her
#     own attention was needed elsewhere. Nothing about the work is wrong.
#   * ``interrupted`` -- the process died; the work may have been paid for.
#   * ``privacy_locked`` / ``consent_required`` -- refused before dispatch.
#   * ``budget_exhausted`` -- refused before dispatch.
#   * ``no_material`` -- a reading step over a project holding nothing to read
#     (§17 criterion 1). Blocked: "there was nothing to work on" is a
#     constraint on the work, not a defect in it, and reporting it as a fault
#     would say the reading broke when it was never attempted.
#   * ``no_output_expected`` -- the executor DECLARED it produces nothing
#     (§6's `virtual`). Blocked, and the read face says so explicitly through
#     ``expected_no_output``, because "nothing was owed" is not the same claim
#     as "an external party stopped it" even though both land here.
#
# ``provider_failed`` and ``empty_draft`` are deliberately ABSENT: those mean
# the thing was tried and did not work -- the first because the call broke,
# the second because a model was asked and returned nothing. Collapsing them
# with a block would make a real fault look like bad luck.
BLOCKED_REASONS = frozenset(
    {
        "cancelled",
        "foreground_preempted",
        "interrupted",
        "privacy_locked",
        "consent_required",
        "budget_exhausted",
        "no_material",
        "no_output_expected",
        "deadline_exceeded",
    }
)

# A success without a result_ref cannot claim ``artifact_created``: the class
# says "an artifact came out", and the executor's invariant (INV-01) is that
# succeeded implies a real artifact. If that ever disagrees, the honest class
# is "nothing came out that I can point at", not the flattering one.
_ARTIFACT_READY_PHASES = frozenset({"succeeded"})


async def classify_attempt(conn: Any, *, attempt_id: str) -> dict[str, Any]:
    """Classify one attempt from facts already on disk.

    Returns a dict with exactly one primary class. Never returns ``None`` and
    never returns a member of ``PENDING_CONSUMER_KINDS``; ``supported`` says
    which subset this read covers, so a caller can tell "this produced
    nothing" from "this is not something I can say yet".

    Raises when the attempt does not exist or has not terminated: those are
    read failures, and answering them with ``no_meaningful_progress`` would
    be a fabricated claim (see the module docstring).
    """
    row = (
        await conn.execute(
            text(
                """
                SELECT a.phase, a.reason_code, a.result_ref,
                       s.completed_artifact_id, s.project_id, s.activity_kind
                FROM activity_attempts a
                JOIN activity_steps s ON s.step_id = a.step_id
                WHERE a.attempt_id = :aid
                """
            ),
            {"aid": attempt_id},
        )
    ).first()
    if row is None:
        raise LookupError(f"unknown attempt: {attempt_id}")

    phase = str(row[0])
    reason = str(row[1]) if row[1] is not None else None
    result_ref = str(row[2]) if row[2] is not None else None
    completed_artifact = str(row[3]) if row[3] is not None else None

    if phase in NON_TERMINAL_PHASES:
        raise LookupError(f"attempt has not terminated: {attempt_id} ({phase})")

    if phase in _ARTIFACT_READY_PHASES and result_ref is not None:
        outcome = "artifact_created"
    elif reason is not None and reason in BLOCKED_REASONS:
        outcome = "blocked"
    else:
        outcome = "no_meaningful_progress"

    assert outcome in UNCLASSIFIED_SUPPORTED, outcome  # noqa: S101 - internal invariant
    return {
        "attempt_id": attempt_id,
        "outcome": outcome,
        "phase": phase,
        "reason_code": reason,
        "result_ref": result_ref,
        "artifact_id": completed_artifact,
        "supported": sorted(UNCLASSIFIED_SUPPORTED),
        # Two lists, two reasons. A shell (or the next slice) can tell "the
        # extractor is not wired yet" from "the ledger cannot answer this".
        "pending_consumer": sorted(PENDING_CONSUMER_KINDS),
        "unlinked": sorted(UNLINKED_KINDS),
        # True only when the executor declared it produces nothing and none
        # arrived: "nothing was owed" rather than "something stopped it".
        # Without it, a rest and a refusal read identically as `blocked`,
        # and §6's `virtual` would be invisible in the diary.
        "expected_no_output": reason == "no_output_expected",
    }