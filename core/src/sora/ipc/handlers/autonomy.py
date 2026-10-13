"""Goals, autonomy configuration and initiative arbitration.

Moved verbatim from server.py's if-chain (architecture-evolution §A2, R1).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sora.protocol import (
    CommandType,
    Envelope,
    make_conversation_event,
    make_error,
)

logger = logging.getLogger(__name__)


async def _autonomy_status_payload(ctx: Any) -> dict[str, Any]:
    """One shared payload for autonomy.status and the configure receipt.

    Both answers must describe the *same* state: a configure reply that echoed
    something other than what status would say next would let the shell show a
    switch that disagrees with the gates actually in force.
    """

    from sora.application.activity_autonomy import diagnose, work_is_pending

    status = diagnose(
        now=datetime.now(UTC),
        policy=ctx.autonomy_policy,
        steps=ctx.steps,
        # Without this the payload would report every configuration gate
        # green and say nothing about there being no work, which is the one
        # answer that most needs saying.
        work_pending=await work_is_pending(ctx.initiatives),
        vault_open=(
            True
            if ctx.vault_service is None
            else ctx.vault_service.status().state in {"unlocked", "missing"}
        ),
        busy=bool(ctx.runs.has_active_run()) if ctx.runs is not None else False,
        pending_tools=(
            int(await ctx.conversations.count_proposed_tools())
            if getattr(ctx, "conversations", None) is not None
            else 0
        ),
        last_reason=ctx.autonomy_last_reason,
    )
    # Whether the tick loop actually exists. The policy being enabled without a
    # heartbeat means the switch is on but nothing ticks -- with on-demand
    # start that is a start failure worth surfacing, not a state to hide.
    heartbeat_running = (
        bool(ctx.autonomy_heartbeat_running())
        if ctx.autonomy_heartbeat_running is not None
        else None
    )
    status["heartbeat_running"] = heartbeat_running
    # The latest recorded decision, so both the status view and the configure
    # receipt can show the evidence behind the current switch position. A store
    # that cannot answer reports None rather than pretending no decision exists.
    if ctx.autonomy_config is not None:
        try:
            last = await ctx.autonomy_config.last_event()
        except Exception:  # noqa: BLE001 - a status view must not raise
            last = None
        status["last_event"] = last.to_dict() if last is not None else None
    budget = ctx.autonomy_budget
    status["budget"] = (
        {
            "request_count": budget.request_count,
            "input_tokens": budget.input_tokens,
            "output_tokens": budget.output_tokens,
        }
        if budget is not None
        else None
    )
    # F1 chat guard visibility: the limits in force plus what today's chat
    # turns have actually spent, straight from the ledger. None means the
    # offline profile -- no gateway, so no budget exists to describe.
    status["chat_budget"] = None
    if ctx.chat_budget is not None:
        limits = ctx.chat_budget_limits() if ctx.chat_budget_limits is not None else None
        try:
            snap = await ctx.chat_budget.snapshot(scope="chat")
            today = snap.get("held", {})
        except Exception:  # noqa: BLE001 - a status view must not raise
            today = None
        status["chat_budget"] = {
            "limits": (
                {
                    "request_count": limits.request_count,
                    "input_tokens": limits.input_tokens,
                    "output_tokens": limits.output_tokens,
                }
                if limits is not None
                else None
            ),
            "today": today,
        }
    # model-face-routing §4.1: the frozen slot -> face selection, so a
    # diagnostic never has to re-derive routing from raw environment.
    status["selected_faces"] = dict(ctx.selected_faces)
    return status


async def goal_create(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.goals is None:
        return make_error("unavailable", "goals not initialized")
    title = str(envelope.payload.get("title", "未命名目标"))
    kind = str(envelope.payload.get("kind", "project"))
    raw_owner = envelope.payload.get("owner")
    steps = envelope.payload.get("steps") or []
    raw_parent = envelope.payload.get("parent_id")
    try:
        # §3: the tree rules (parent must exist; the ladder only descends)
        # and the owner vocabulary live in the store, so a refusal here is
        # the store explaining the shape it refused -- same contract as
        # goal.status. Without the catch an illegal tree edge or a fourth
        # owner would surface as a server fault.
        goal = await ctx.goals.create_goal(
            title=title,
            kind=kind,
            owner=str(raw_owner) if raw_owner else "companion",
            steps=[str(s) for s in steps],
            parent_id=str(raw_parent) if raw_parent else None,
        )
    except ValueError as exc:
        return make_error("goal_error", str(exc))
    return make_conversation_event("goal.state", {"goal": goal})


async def goal_list(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.goals is None:
        return make_error("unavailable", "goals not initialized")
    st = envelope.payload.get("status")
    raw_owner = envelope.payload.get("owner")
    try:
        # §3: 「不能混成一个待办列表」 has to be reachable from the wire,
        # so the shell can ask for ONE owner's list; a bad owner comes back
        # as the store's refusal rather than a server fault.
        goals = await ctx.goals.list_goals(
            status=str(st) if st is not None else "active",
            owner=str(raw_owner) if raw_owner else None,
        )
    except ValueError as exc:
        return make_error("goal_error", str(exc))
    return make_conversation_event("goal.state", {"goals": goals})


async def goal_advance(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.goals is None:
        return make_error("unavailable", "goals not initialized")
    gid = str(envelope.payload.get("goal_id", ""))
    goal = await ctx.goals.advance_goal(gid)
    if goal is None:
        return make_error("goal_error", "not found")
    return make_conversation_event("goal.state", {"goal": goal})


async def goal_status(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.goals is None:
        return make_error("unavailable", "goals not initialized")
    gid = str(envelope.payload.get("goal_id", ""))
    try:
        # §4: a failed or abandoned goal needs a reason. The store refuses it
        # without one, so a refusal here means "no reason was given" and not
        # "the goal does not exist" -- both surface as goal_error with the
        # store's own message rather than a generic failure.
        goal = await ctx.goals.set_goal_status(
            gid,
            str(envelope.payload.get("status", "active")),
            reason=str(envelope.payload["reason"])
            if envelope.payload.get("reason")
            else None,
        )
    except ValueError as exc:
        return make_error("goal_error", str(exc))
    return make_conversation_event("goal.state", {"goal": goal})


async def goal_propose(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.goals is None:
        return make_error("unavailable", "goals not initialized")
    title = str(envelope.payload.get("title", "未命名目标"))
    kind = str(envelope.payload.get("kind", "project"))
    raw_owner = envelope.payload.get("owner")
    steps = envelope.payload.get("steps") or []
    raw_parent = envelope.payload.get("parent_id")
    try:
        # §4: a proposal enters at candidate and carries the success
        # criterion §4 will later require. The store refuses a criterion-
        # free proposal and any illegal shape, so a refusal here is the
        # store explaining itself -- same contract as goal.status.
        goal = await ctx.goals.propose_goal(
            title=title,
            success_criteria=str(envelope.payload.get("success_criteria", "")),
            kind=kind,
            owner=str(raw_owner) if raw_owner else "companion",
            steps=[str(s) for s in steps],
            parent_id=str(raw_parent) if raw_parent else None,
        )
    except ValueError as exc:
        return make_error("goal_error", str(exc))
    return make_conversation_event("goal.state", {"goal": goal})


async def goal_accept(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.goals is None:
        return make_error("unavailable", "goals not initialized")
    gid = str(envelope.payload.get("goal_id", ""))
    try:
        goal = await ctx.goals.accept_goal(gid)
    except ValueError as exc:
        # §4: only the candidate edge may be accepted, and only with a
        # success criterion anyone can check -- both refusals come from
        # the store, not from a guess made here.
        return make_error("goal_error", str(exc))
    if goal is None:
        return make_error("goal_error", "not found")
    return make_conversation_event("goal.state", {"goal": goal})


async def goal_explain(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.goals is None:
        return make_error("unavailable", "goals not initialized")
    raw = envelope.payload.get("goal_id")
    # §14: explain_active_goal() answers 「她现在在忙什么，为什么是这个」
    # from rows that already exist. No active goal is a quiet answer (null
    # explanation), not an error -- same discipline as the wait producer.
    explanation = await ctx.goals.explain_active_goal(
        str(raw) if raw else None
    )
    return make_conversation_event("goal.explain", {"explanation": explanation})


async def autonomy_configure(ctx: Any, envelope: Envelope) -> Envelope:
    # R12: the write entrance for the switch and the budget. Read-only
    # before this, the only way to change either was an environment
    # variable and a restart, which left "stop her now" with no
    # user-reachable answer. Every decision lands in the ledger as an
    # event, mirroring the consent gate, and a disable preempts the step
    # in flight through the same coordinator a user turn uses.
    if ctx.steps is None or ctx.autonomy_config is None:
        return make_error("unavailable", "autonomy runtime not initialized")
    if ctx.autonomy_policy is None or ctx.autonomy_budget is None:
        # Same refusal as the read side: a context that never captured a
        # policy has no running autonomy to reconfigure, and guessing one
        # from the environment here would configure nothing that runs.
        return make_error(
            "unavailable", "autonomy policy not captured; run through the app factory"
        )
    from sora.application.autonomy_config import (
        normalize_budget_dimension,
        normalize_hours,
    )

    enabled = envelope.payload.get("enabled")
    if not isinstance(enabled, bool):
        return make_error("invalid_request", "enabled must be a boolean")
    try:
        start, end = normalize_hours(
            envelope.payload.get("allowed_start_hour"),
            envelope.payload.get("allowed_end_hour"),
            current_start=int(ctx.autonomy_policy.allowed_start_hour),
            current_end=int(ctx.autonomy_policy.allowed_end_hour),
        )
        budget_changes: dict[str, int] = {}
        for dimension in ("request_count", "input_tokens", "output_tokens"):
            if envelope.payload.get(dimension) is not None:
                budget_changes[dimension] = normalize_budget_dimension(
                    envelope.payload[dimension], dimension
                )
    except ValueError as exc:
        return make_error("invalid_request", str(exc))
    event = await ctx.autonomy_config.record(
        enabled=enabled,
        allowed_start_hour=start,
        allowed_end_hour=end,
        request_count=budget_changes.get("request_count"),
        input_tokens=budget_changes.get("input_tokens"),
        output_tokens=budget_changes.get("output_tokens"),
        source_evidence_id=(
            str(envelope.payload["source_evidence_id"])
            if envelope.payload.get("source_evidence_id")
            else None
        ),
    )
    # Fold the full ledger over the values currently in force. The fold is
    # idempotent for these semantics -- the last event always owns the
    # switch and the hours, and absent budget dimensions inherit -- so
    # reading the ledger once here and adopting its snapshot keeps the
    # context, the step service and the diagnostic on one object instead
    # of three copies that can disagree.
    effective = await ctx.autonomy_config.effective(ctx.autonomy_policy, ctx.autonomy_budget)
    was_enabled = bool(ctx.autonomy_policy.enabled)
    now_enabled = bool(effective.policy.enabled)
    ctx.autonomy_policy = effective.policy
    ctx.autonomy_budget = effective.budget
    # Budget semantics: "no new reservations beyond the new cap". Existing
    # holds keep their encumbrance; the next reserve is measured against
    # the new ceiling. Nothing already spent is refunded.
    ctx.steps.update_budget_limits(effective.budget)
    if was_enabled and not now_enabled and ctx.step_coordinator is not None:
        # Constraint ①: turning her off mid-step preempts through the
        # existing path. The attempt ends interrupted, the reservation
        # stays unknown (the call may already be billed), the project
        # stays active -- being switched off is not being cancelled.
        await ctx.step_coordinator.invalidate(reason="autonomy_disabled")
    if not was_enabled and now_enabled and ctx.autonomy_start_heartbeat is not None:
        # Without this, enabling at runtime would only flip a flag nothing
        # ever reads: the heartbeat did not exist because startup did not
        # create it. Starting it is best-effort -- the ledger already has
        # the decision, so a failed start is visible in `autonomy.status`
        # as heartbeat_running=false rather than silently undoing the user.
        try:
            ctx.autonomy_start_heartbeat()
        except Exception:  # noqa: BLE001 - scheduling must not fail the reply
            logger.warning("autonomy.configure could not start the heartbeat")
    status = await _autonomy_status_payload(ctx)
    status["last_event"] = event.to_dict()
    return make_conversation_event("autonomy.state", status)


async def autonomy_status(ctx: Any, envelope: Envelope) -> Envelope:
    # Read-only. The switch and the budget are environment variables read
    # once at startup, so without this the only way to answer "why is she
    # never acting on her own" is to read the source.
    if ctx.steps is None:
        return make_error("unavailable", "step runtime not initialized")
    if ctx.autonomy_policy is None:
        # A context that never captured a policy has no running autonomy to
        # describe. Reporting a re-read of the environment here would be a
        # guess dressed as an observation.
        return make_error(
            "unavailable", "autonomy policy not captured; run through the app factory"
        )
    status = await _autonomy_status_payload(ctx)
    return make_conversation_event("autonomy.state", status)


async def _care_offer_feedback(
    ctx: Any, *, kind: str | None, candidate_id: str, accept: bool
) -> None:
    """A decided care offer moves her signals (needs-signal-slice §2).

    The needs slice's registered follow-up: care accept fed connection and
    order, a refusal trimmed autonomy — "she offered and was turned down".
    Without it the signals only ever see step outcomes, so the one event
    that most directly concerns her own initiative went unrecorded.

    Best-effort by the same rule as the step hook in app.py: the decision is
    already persisted and the reply is already shaped, so a failed signal
    write must not turn a recorded decision into an IPC error. The `kind`
    argument lets the caller skip the read entirely when it already knows
    the candidate is not a care offer; the IPC path passes None and reads it.
    """
    if getattr(ctx, "needs", None) is None:
        return
    try:
        from sora.application.life_loop import CARE_OFFER_KIND

        if kind is None:
            kind = await ctx.initiatives.kind_of(candidate_id)
        if kind != CARE_OFFER_KIND:
            return
        await ctx.needs.apply_event(
            deltas=(
                {"connection": 0.06, "order": 0.06} if accept else {"autonomy": -0.02}
            ),
            source="care_offer_" + ("accepted" if accept else "rejected"),
            now_iso=datetime.now(UTC).isoformat(),
        )
    except Exception:  # noqa: BLE001 - never fail the decision over bookkeeping
        logger.debug("care offer needs feedback skipped", exc_info=True)


async def initiative_list(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.initiatives is None:
        return make_error("unavailable", "initiatives not initialized")
    items = await ctx.initiatives.list_proposed()
    return make_conversation_event("initiative.state", {"candidates": items})


async def initiative_arbitrate(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.initiatives is None:
        return make_error("unavailable", "initiatives not initialized")
    cid = str(envelope.payload.get("candidate_id", ""))
    if not cid:
        return make_error("initiative_error", "candidate_id required")
    from sora.application.life import InitiativeArbiter

    # 11.8: focus copresence delays proactive candidates — the shell's
    # busy flag cannot override the explicit quiet-coexistence mode.
    focus_busy = False
    if ctx.copresence is not None:
        active = await ctx.copresence.active()
        focus_busy = active is not None and active.get("mode") == "focus"
    decision = await ctx.initiatives.arbitrate(
        cid,
        arbiter=InitiativeArbiter(),
        busy=bool(envelope.payload.get("busy", False)) or focus_busy,
        pending_tools=int(envelope.payload.get("pending_tools", 0)),
    )
    return make_conversation_event(
        "initiative.state",
        {
            "candidate_id": decision.candidate_id,
            "allowed": decision.allowed,
            "reason": decision.reason,
        },
    )


async def initiative_decide(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.initiatives is None:
        return make_error("unavailable", "initiatives not initialized")
    cid = str(envelope.payload.get("candidate_id", ""))
    accept = bool(envelope.payload.get("accept", False))
    res = await ctx.initiatives.decide(cid, accept=accept)
    await _care_offer_feedback(ctx, kind=None, candidate_id=cid, accept=accept)
    return make_conversation_event("initiative.state", res)


HANDLERS = {
    CommandType.GOAL_CREATE: goal_create,
    CommandType.GOAL_LIST: goal_list,
    CommandType.GOAL_ADVANCE: goal_advance,
    CommandType.GOAL_STATUS: goal_status,
    CommandType.GOAL_PROPOSE: goal_propose,
    CommandType.GOAL_ACCEPT: goal_accept,
    CommandType.GOAL_EXPLAIN: goal_explain,
    CommandType.AUTONOMY_CONFIGURE: autonomy_configure,
    CommandType.AUTONOMY_STATUS: autonomy_status,
    CommandType.INITIATIVE_LIST: initiative_list,
    CommandType.INITIATIVE_ARBITRATE: initiative_arbitrate,
    CommandType.INITIATIVE_DECIDE: initiative_decide,
}
