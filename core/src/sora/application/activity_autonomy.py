"""Autonomy: she may take one step on her own (11.5 B4 R4).

This module is the difference between "the app has a step runtime" and
"she has something she is doing". That makes it the most dangerous slice so far,
so every gate here is a refusal by default and the selection is deliberately
narrow:

**What may be executed.** Only candidates produced by B3 from real stalled
next steps, i.e. ones that carry a ``source_evidence_id`` and a real
``project_id``. Due-commitment candidates are NOT executed: a commitment is a
promise to the *user*, and silently acting on it is not the same as keeping it.
Those stay on the surface path (C4 decides when to tell the user).

**Why not "pick whatever is interesting".** Design B4.2 forbids inventing an
activity just because time passed. Every autonomous step must trace to a row
that already exists, which is also what makes "why did she do this?" answerable
from the step's own ``proposal_id``.

**Gates, in order.** Each one is a separate reason code so the answer to
"why didn't she do anything" is never a shrug:

```text
enabled → allowed hours → vault → busy (user turn) → pending tools
  → consent → arbiter (quiet hours / surface budget / expiry / state)
  → budget → one step per tick
```

**Foreground priority** closes the R3 gap the design calls for (B4.3): a user
turn running means no autonomous dispatch at all. This is checked twice -- once
by the heartbeat's own gate and once here, because the heartbeat gate is
scheduling and this one is authority.

**No implicit retry.** A step that fails stays failed. Retrying autonomously
would spend budget to repeat a failure without anyone asking; retries go through
``project.step.retry``, which requires naming the attempt.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sora.application.activity_execution import ActivityStepService, StepCommand
from sora.application.life import InitiativeArbiter
from sora.application.life_loop import NEXT_STEP_STALLED_KIND

logger = logging.getLogger(__name__)

# Closed set, so "she did nothing" always has a name.
AUTONOMY_REASONS = frozenset(
    {
        "disabled",
        "outside_allowed_hours",
        "vault_sealed",
        "busy",
        "pending_tools",
        "consent_required",
        "no_candidate",
        "arbiter_denied",
        "budget_exhausted",
        "project_not_active",
        "executed",
    }
)

# Which executor kind to prefer when several are registered.
#
# Local curation FIRST, and that is a cost decision, not a taste one
# (goals-life §15's 「用户不在线时大量调用模型制造生活」, §9's Routine).
# ``memory_curation`` reads what the project already holds and reorganizes it
# on this machine: no Provider, no tokens, no budget reservation. ``story`` and
# ``reading`` each open a paid call.
#
# The order used to be the reverse, on the reasoning that "a stalled next step
# on her own project is usually creative work". But ``_pick_kind`` is not
# consulted per-project -- it is consulted once per tick, before anyone knows
# what the step actually needs -- so a creative-first order means every idle
# tick spends a model call even when a purely local pass would have covered
# the same project. The spend is still bounded (20 requests / 8k output tokens
# a day by default), so this was never unbounded; it was paying the expensive
# option for work the cheap one could do.
#
# Not a prohibition: when the local kind is unregistered, or a provider is
# what makes the work possible at all, the paid kinds are still chosen. The
# autonomy budget, allowed hours, consent and companion-only gates all apply
# unchanged.
PREFERRED_KINDS = ("memory_curation", "story", "reading")

# A finished step becomes a candidate rather than a popup (design B4.7). C4 then
# decides *when* the user hears about it, through the same quiet-hours and
# surface-budget gate as any other proactive moment. Creating the candidate is
# not the same as surfacing it, which is the whole point.
COMPLETED_STEP_KIND = "autonomy_step_completed"

# Long enough that a user away for a day still finds it; short enough that a
# two-week-old "she finished something" is not news.
COMPLETED_STEP_TTL = timedelta(days=1)


@dataclass(frozen=True, slots=True)
class AutonomyPolicy:
    """The user-visible terms under which she may act on her own.

    Defaults are the conservative end of everything: off, a daytime-only
    window, one step per tick. Design B4.1 requires scope, allowed hours,
    per-step and cumulative budget, and a failure ceiling; the budget and
    failure parts live in the budget ledger and the attempt table respectively,
    because duplicating them here would create a second source of truth.
    """

    enabled: bool = False
    allowed_start_hour: int = 9
    allowed_end_hour: int = 22
    max_steps_per_tick: int = 1
    # Only companion-owned projects are hers to advance unprompted. A shared
    # project needs the user in the loop.
    only_companion_projects: bool = True

    def allows_hour(self, now: datetime) -> bool:
        """Local wall-clock window, evaluated where she lives.

        The companion's day is the user's day, so this uses the machine's local
        hour rather than the passed timestamp's UTC hour -- a deployment whose
        clock is UTC would otherwise be active at 3am local.
        """

        hour = now.astimezone().hour
        if self.allowed_start_hour <= self.allowed_end_hour:
            return self.allowed_start_hour <= hour < self.allowed_end_hour
        # A window that wraps midnight (e.g. 22-07).
        return hour >= self.allowed_start_hour or hour < self.allowed_end_hour


@dataclass(frozen=True, slots=True)
class AutonomyReport:
    """What one autonomy pass decided. Content-free apart from the reason."""

    executed: int = 0
    reason: str = "no_candidate"
    candidate_id: str | None = None
    step_id: str | None = None
    denied: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "executed": self.executed,
            "reason": self.reason,
            "candidate_id": self.candidate_id,
            "step_id": self.step_id,
            "denied": list(self.denied),
        }


#: Every way a tick can decline, in the order the gates are evaluated. This is
#: the single list the diagnostic below reports from, so "why is she not doing
#: anything" cannot drift away from "why did the tick decline".
DECLINE_REASONS: tuple[str, ...] = (
    "disabled",
    "outside_allowed_hours",
    "vault_sealed",
    "busy",
    "pending_tools",
    "consent_required",
    "no_candidate",
    "no_executor",
    "arbiter_denied",
    "project_not_active",
    "budget_exhausted",
    "executed",
)

#: A reason the user can act on, as opposed to a moment-in-time condition. Only
#: these are worth surfacing as "here is what to change"; "busy" is a fact about
#: the last second, not a setting.
ACTIONABLE_REASONS: frozenset[str] = frozenset(
    {
        "disabled",
        "outside_allowed_hours",
        "vault_sealed",
        "consent_required",
        "no_candidate",
        "no_executor",
        "project_not_active",
    }
)


def diagnose(
    *,
    now: datetime,
    policy: AutonomyPolicy,
    steps: ActivityStepService,
    work_pending: bool | None = None,
    vault_open: bool = True,
    busy: bool = False,
    pending_tools: int = 0,
    consent_granted: bool | None = None,
    last_reason: str | None = None,
) -> dict[str, Any]:
    """Explain, in one payload, why she is or is not acting on her own.

    "She never does anything by herself" is otherwise unanswerable: the switch
    and the budget live in environment variables read at startup, and the
    heartbeat swallows its tick outcome. Every gate the tick evaluates is
    reported here, including the ones that passed, so the answer does not have
    to be inferred from an absence.

    Deliberately a pure function. The one gate that needs a query
    (``work_pending``) is computed by the caller, which holds the store, and
    arrives as ``None`` when it could not be determined. A helper whose job is
    to explain the world should not itself be doing I/O -- and a diagnostic that
    quietly assumes there is nothing to do is the exact failure this exists to
    remove.

    ``None`` is reported as ``unknown``, and unknown never blocks: not knowing
    is not a failure state. The order of ``gates`` is a *fix-these-first* order
    chosen on purpose; it is not the tick's evaluation order and the two differ
    in one place, explained at the return statement below.
    """

    gates: list[dict[str, Any]] = [
        {"gate": "disabled", "passing": bool(policy.enabled)},
        {"gate": "outside_allowed_hours", "passing": policy.allows_hour(now)},
        {"gate": "vault_sealed", "passing": bool(vault_open)},
        {"gate": "busy", "passing": not busy},
        {"gate": "pending_tools", "passing": pending_tools == 0},
        {
            "gate": "consent_required",
            "passing": consent_granted is not False,
        },
    ]
    kinds = steps.available_kinds()
    # Order matters and is deliberate: work first, then executors. Installing an
    # executor while the queue is empty changes nothing, so the actionable
    # answer comes first even though the tick looks for a candidate first too.
    # Configuration alone does not mean she has anything to do -- without this
    # gate a fully configured Core with an empty queue reports every gate green
    # and nothing else, which is indistinguishable from a feature that is broken.
    gates.append(
        {
            "gate": "no_work_pending",
            "passing": work_pending,
            "unknown": work_pending is None,
        }
    )
    gates.append({"gate": "no_executor", "passing": bool(kinds)})

    blocking = [g["gate"] for g in gates if g["passing"] is False]
    return {
        "enabled": bool(policy.enabled),
        "policy": {
            "allowed_start_hour": policy.allowed_start_hour,
            "allowed_end_hour": policy.allowed_end_hour,
            "max_steps_per_tick": policy.max_steps_per_tick,
            "only_companion_projects": policy.only_companion_projects,
        },
        "available_kinds": list(kinds),
        "gates": gates,
        # Deliberately *not* the tick's evaluation order. The tick checks for a
        # candidate before it looks for an executor, and collapses "nothing I
        # can run" into no_candidate; the order here puts no_work_pending first
        # because it is the better advice -- installing an executor while the
        # queue is empty changes nothing. The list is a fix-these-first order,
        # and it is a judgement, not a mirror. ``test_..._fix_first_order``
        # pins it so the divergence stays intentional.
        "blocked_by": blocking[0] if blocking else None,
        "blocked_by_all": blocking,
        "actionable": [r for r in (last_reason,) if r in ACTIONABLE_REASONS],
        "last_reason": last_reason,
    }


async def work_is_pending(initiatives: Any | None) -> bool | None:
    """Is there anything she could act on right now?

    A bounded, indexed existence check rather than a count: the question is
    "is the queue empty", and counting rows nobody will read is waste. Returns
    ``None`` when it cannot tell, so a diagnostic error does not become a
    confident false.
    """

    if initiatives is None:
        return None
    try:
        return len(await initiatives.list_proposed(limit=1)) > 0
    except Exception:  # noqa: BLE001 - a diagnostic must not raise
        logger.warning("autonomy: proposed-offer probe failed", exc_info=True)
        return None


async def run_autonomous_step(
    *,
    now: datetime,
    initiatives: Any,
    activity: Any,
    steps: ActivityStepService,
    policy: AutonomyPolicy,
    arbiter: InitiativeArbiter | None = None,
    busy: bool = False,
    pending_tools: int = 0,
    vault_open: bool = True,
    consent_granted: bool | None = None,
) -> AutonomyReport:
    """At most one autonomous step per call. Never invents a reason to act."""

    gate = arbiter or InitiativeArbiter()
    denied: list[str] = []

    if not policy.enabled:
        # Off by default. This is the single most important line in the module:
        # without it every other gate is decoration.
        return AutonomyReport(reason="disabled")
    if not policy.allows_hour(now):
        return AutonomyReport(reason="outside_allowed_hours")
    if not vault_open:
        return AutonomyReport(reason="vault_sealed")
    if busy:
        # B4.3: the user's turn outranks her task. Not deferred -- the next tick
        # re-decides from scratch.
        return AutonomyReport(reason="busy")
    if pending_tools > 0:
        return AutonomyReport(reason="pending_tools")
    if consent_granted is False:
        return AutonomyReport(reason="consent_required")

    candidates = await initiatives.list_proposed()
    if not candidates:
        return AutonomyReport(reason="no_candidate")

    # Oldest first, with a stable tiebreak. ``list_proposed`` returns newest
    # first, so without this a long-waiting candidate would keep losing to a
    # fresh one. The tiebreak matters because a whole producer pass shares one
    # timestamp: without it, "which step did she pick" would depend on SQLite's
    # scan order, which is exactly the "refreshed the page and she changed her
    # mind" failure design §14.1 forbids.
    ordered = sorted(
        candidates,
        key=lambda item: (str(item.get("created_at") or ""), str(item.get("candidate_id") or "")),
    )
    chosen = None
    for candidate in ordered:
        # Only stalled next steps are executable. A due commitment is a promise
        # to the user and is surfaced, not silently acted on.
        if candidate.get("kind") != NEXT_STEP_STALLED_KIND:
            denied.append(f"{candidate.get('candidate_id')}:not_executable")
            continue
        payload = candidate.get("payload") or {}
        if not payload.get("project_id") or not candidate.get("source_evidence_id"):
            denied.append(f"{candidate.get('candidate_id')}:no_source")
            continue
        decision = await initiatives.arbitrate(
            candidate["candidate_id"],
            arbiter=gate,
            now=now,
            busy=busy,
            pending_tools=pending_tools,
        )
        if not decision.allowed:
            denied.append(f"{candidate['candidate_id']}:{decision.reason}")
            continue
        chosen = candidate
        break

    if chosen is None:
        return AutonomyReport(reason="arbiter_denied", denied=tuple(denied))

    payload = chosen["payload"] or {}
    project_id = str(payload["project_id"])
    project = await activity.get_project(project_id)
    if project is None or project.get("status") != "active":
        return AutonomyReport(reason="project_not_active", denied=tuple(denied))
    if policy.only_companion_projects and project.get("owner") != "companion":
        # Her own work only: advancing a shared project unprompted would be
        # spending the user's project without asking.
        denied.append(f"{chosen['candidate_id']}:not_companion")
        return AutonomyReport(reason="arbiter_denied", denied=tuple(denied))

    kind = _pick_kind(steps)
    if kind is None:
        return AutonomyReport(reason="no_candidate", denied=tuple(denied))

    command = StepCommand(
        project_id=project_id,
        activity_kind=kind,
        # She is the one acting, so the companion consent gate applies to her.
        actor="companion",
        trigger="autonomous",
        # Deterministic per candidate, so a repeat tick cannot start a second
        # step for the same proposal even if the first result was lost.
        idempotency_key=f"auto:{chosen['candidate_id']}",
        expected_project_revision=int(project["revision"]),
        input_refs=({"source_id": str(chosen["source_evidence_id"]), "revision": None},),
        proposal_id=str(chosen["candidate_id"]),
    )

    try:
        snapshot = await steps.execute(command)
    except Exception:
        # An autonomy failure is never worth crashing the heartbeat, and it is
        # never worth retrying here (B4.5/§12 R4: no implicit retry).
        logger.warning("autonomous step failed", extra={"candidate_id": chosen["candidate_id"]})
        return AutonomyReport(
            reason="budget_exhausted", candidate_id=chosen["candidate_id"], denied=tuple(denied)
        )

    # Consume the proposal whether the step succeeded or not: a candidate that
    # keeps re-proposing the same work would otherwise be a loop.
    try:
        await initiatives.decide(chosen["candidate_id"], accept=True)
    except Exception:  # noqa: BLE001 - bookkeeping must not fail the tick
        logger.warning(
            "autonomy could not consume proposal",
            extra={"candidate_id": chosen["candidate_id"]},
        )

    if snapshot.phase == "succeeded":
        await _propose_share(
            initiatives=initiatives,
            now=now,
            snapshot=snapshot,
            source_evidence_id=str(chosen["source_evidence_id"]),
        )

    return AutonomyReport(
        executed=1 if snapshot.phase == "succeeded" else 0,
        reason="executed",
        candidate_id=str(chosen["candidate_id"]),
        step_id=snapshot.step_id,
        denied=tuple(denied),
    )


async def _propose_share(
    *,
    initiatives: Any,
    now: datetime,
    snapshot: Any,
    source_evidence_id: str,
) -> None:
    """Offer the finished work to C4 as a candidate, not as a popup (B4.7).

    The distinction that matters: creating a candidate is **not** surfacing it.
    C4's arbiter still decides when the user hears about it, under the same
    quiet-hours and surface budget as any other proactive moment. Writing the
    result straight into the conversation stream instead would make every
    autonomous step an interruption, which is the failure mode B4.7 names.

    Best-effort by design: failing to propose a share must never turn a
    successful step into a failed one.
    """

    try:
        await initiatives.propose(
            kind=COMPLETED_STEP_KIND,
            reason="她自己完成了一步",
            payload={
                "step_id": snapshot.step_id,
                "project_id": snapshot.project_id,
                "activity_kind": snapshot.activity_kind,
                "artifact_id": snapshot.completed_artifact_id,
                "attempt_no": snapshot.attempt_no,
            },
            source_evidence_id=source_evidence_id,
            now=now,
            expires_in=COMPLETED_STEP_TTL,
        )
    except Exception:  # noqa: BLE001 - a share offer is never worth a lost step
        logger.warning("autonomy could not offer the finished step for sharing")


def _pick_kind(steps: ActivityStepService) -> str | None:
    """First preferred kind that actually has an executor.

    Asking what is registered (rather than what is configured) is what keeps the
    zero-Provider promise true with no model: the local kind is returned and
    autonomy cannot promise creative work it cannot do.

    With a model configured the registration set is all three, so the choice is
    made by ``PREFERRED_KINDS`` instead -- and that is why the local kind leads
    there. Asking "is a model configured" instead would answer a different
    question: what this tick can do for free comes before what it can do for
    money.
    """

    available = set(steps.available_kinds())
    for kind in PREFERRED_KINDS:
        if kind in available:
            return kind
    return next(iter(sorted(available)), None)
