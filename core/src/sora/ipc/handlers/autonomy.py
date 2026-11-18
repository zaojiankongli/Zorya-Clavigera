"""Goals, autonomy configuration and initiative arbitration.

Moved verbatim from server.py's if-chain (architecture-evolution §A2, R1).
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from typing import Any

from sora.protocol import (
    CommandType,
    Envelope,
    make_conversation_event,
    make_error,
)

logger = logging.getLogger(__name__)

# The budget scopes a human may reconcile. Both are written by production code
# (`mark_unknown` from a cancelled step and from a cancelled/timed-out chat
# stream) and neither had an entrance before. Kept as a literal rather than
# imported: the ledger module owns dimensions, not scope names, and a typo here
# must be caught by `autonomy.reconcile`'s own validation.
RECONCILABLE_SCOPES = frozenset({"autonomy", "chat"})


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
    # R3b: the fast watchdog has its own counters. "Running but never fired"
    # and "not running at all" look identical from the heartbeat flag alone.
    pulse = ctx.presence_pulse
    status["pulse"] = (
        {
            "policy": pulse.policy.name,
            "ticks": pulse.state.ticks,
            "skipped_busy": pulse.state.skipped_busy,
            "skipped_gap": pulse.state.skipped_gap,
            "fired": pulse.state.fired,
        }
        if pulse is not None
        else None
    )
    # R4b: 观众回答的计数。None 表示这一项没开，与「开着但一条没答」是两件事。
    speaker = ctx.audience_speaker
    status["audience"] = speaker.stats() if speaker is not None else None
    # R5: 桌面动作的审计面。available=False 表示没有原生执行器，与「有执行器
    # 但还没动过」是两件事。
    desktop = ctx.desktop_gate
    status["desktop"] = desktop.stats() if desktop is not None else None
    # R7: 节目单只在 stage 节奏下存在。None 表示这一段没排节目单。
    programme = ctx.programme
    status["programme"] = programme.status() if programme is not None else None
    # G9: 话题线同样只在 stage 下存在。active=False 与「没有话题线」是两件事：
    # 前者是直播中途还没起话题，后者是陪伴节奏没有这个概念。
    topic = ctx.topic_thread
    status["topic"] = topic.status() if topic is not None else None
    # G1: 画面感知。None 表示这一项没打开（SORA_PERCEPTION 未设）；available
    # 为假表示打开了但没有执行器可抓屏——两件事分开报。
    perception = ctx.perception
    status["perception"] = perception.status() if perception is not None else None
    # R4b: 观众池自己的计数。被挡下的消息（重复、刷屏、噪声）与「没有人说话」
    # 是两件事，池子的这些计数只有这里读得到。
    gateway = ctx.gateway
    pool = getattr(gateway, "audience", None) if gateway is not None else None
    status["audience_pool"] = pool.stats() if pool is not None else None
    # G1: 游戏代理。available=False 表示没有配引擎——与「配了但这一局还没开始」
    # 是两件事，读的人需要能分辨。
    agent = ctx.game_agent
    status["game_agent"] = (
        {"game_id": agent.game_id, "available": bool(agent.available)}
        if agent is not None
        else None
    )
    # G7: 观众识别。只说开没开：人数要查库，不该出现在每次状态读取里。
    viewers = ctx.viewers
    status["viewers"] = viewers.status() if viewers is not None else None
    # G7: 直播情节的写入计数。None 表示陪伴节奏，没有这场直播。
    live_story = ctx.live_story
    status["live_story"] = live_story.status() if live_story is not None else None
    # G4: 曲库只报有没有接上；曲目数量要查库，不该出现在每次状态读取里。
    status["songbook"] = {"available": ctx.songbook is not None}
    # 记忆：当前 provider 与条数。None 表示这一项没有接上。
    memory_provider = getattr(ctx, "memory", None)
    if memory_provider is None:
        status["memory"] = None
    else:
        memory_stats = await memory_provider.stats()
        status["memory"] = {
            "provider": type(memory_provider).__name__,
            "healthy": await memory_provider.health(),
            "items": memory_stats.items,
            "events": memory_stats.events,
            "by_scope": memory_stats.by_scope,
            "by_type": memory_stats.by_type,
            "forgotten": memory_stats.forgotten,
            "traces": memory_stats.traces,
        }
    # G4: 歌曲段驱动。None 表示陪伴节奏没有节目单；last_reason 报拒绝原因。
    song_driver = ctx.song_driver
    status["song_driver"] = song_driver.status() if song_driver is not None else None
    # G10: 联动。None 表示这一项还没接上；enabled 为假表示没有配对方。
    link = ctx.link_bridge
    status["link"] = link.status() if link is not None else None
    # G5: 播出控制。None 表示没配 obs-websocket；connected 为假表示配了但没连上。
    broadcast = ctx.broadcast
    status["broadcast"] = broadcast.status() if broadcast is not None else None
    # G5: 播出推进。None 表示没有节目单或没有配 OBS。
    sync = ctx.broadcast_sync
    status["broadcast_sync"] = sync.status() if sync is not None else None
    # G5: 播出警报的触发计数。None 表示没有配 OBS。
    alerts = ctx.broadcast_alerts
    status["broadcast_alerts"] = alerts.status() if alerts is not None else None
    # The latest recorded decision, so both the status view and the configure
    # receipt can show the evidence behind the current switch position. A store
    # that cannot answer reports None rather than pretending no decision exists.
    if ctx.autonomy_config is not None:
        try:
            last = await ctx.autonomy_config.last_event()
        except Exception:  # noqa: BLE001 - a status view must not raise
            logger.warning("autonomy: last decision read failed", exc_info=True)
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
            logger.warning("autonomy: chat budget snapshot read failed", exc_info=True)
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
        # Stranded chat holds, named like the autonomy ones. `today` above shows
        # the budget going down; these say why. Without them a user who cancels
        # long replies watches the number shrink with no explanation and no way
        # to act -- and unlike autonomy, nothing else in the product surfaces it.
        status["chat_budget"]["stranded"] = None
        status["chat_budget"]["stranded_periods"] = None
        try:
            status["chat_budget"]["stranded"] = await ctx.chat_budget.stranded(
                scope="chat"
            )
            # Older periods, for the same reason as the autonomy block: `today`
            # is what the budget measures, so an earlier day's holds would
            # otherwise be unreachable -- and `all: true` would answer "nothing
            # to do" while they sat there.
            status["chat_budget"]["stranded_periods"] = (
                await ctx.chat_budget.stranded_periods(scope="chat")
            )
        except Exception:  # noqa: BLE001 - a status view must not raise
            logger.warning("autonomy.status could not read stranded chat holds")
    # model-face-routing §4.1: the frozen slot -> face selection, so a
    # diagnostic never has to re-derive routing from raw environment.
    status["selected_faces"] = dict(ctx.selected_faces)
    # Stranded holds: attempts whose billing outcome nobody knows, still counting
    # against today's cap. They are the one part of the budget the user can act
    # on, and before this they had no surface at all -- a restart leak showed up
    # only as `background_budget` shrinking, with nothing naming the cause. Empty
    # list (not None) when the ledger answers "nothing stranded"; None when the
    # ledger itself is unavailable, so a caller can tell "none" from "unknown".
    status["stranded"] = None
    if ctx.autonomy_ledger is not None:
        try:
            status["stranded"] = await ctx.autonomy_ledger.stranded(scope="autonomy")
            # Older periods still holding unresolved rows. `stranded` above is
            # today only -- that is what the budget measures -- so without this
            # an earlier day's holds are invisible, and `all: true` would report
            # success while leaving them behind. Named so a caller knows to ask
            # for `period_id: "*"` rather than believing the ledger is clean.
            status["stranded_periods"] = (
                await ctx.autonomy_ledger.stranded_periods(scope="autonomy")
            )
        except Exception:  # noqa: BLE001 - a status view must not raise
            logger.warning("autonomy.status could not read stranded holds")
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
    # P-177: this used to be the ONLY goal writer that did not broadcast. Every other
    # one (advance / status / propose / accept) calls _broadcast_goal, so a goal created
    # from another window -- or by her own client -- never reached the shell until a
    # reload. Measured in the goal journey: the card list did not contain a goal Core had
    # just created (`foundInList: false`), which is also why the P-176 step counter
    # never appeared in a browser.
    await _broadcast_goal(ctx, goal)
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


async def _broadcast_goal(ctx: Any, goal: dict[str, Any]) -> None:
    """Tell EVERY window that a goal changed, not just the one that asked.

    The reply of a command reaches only its requester. A goal, though, belongs to
    the relationship: a proposal made in one window (or by the companion's own
    step) has to appear in the other one, or the user has to reload to see it. The
    shell reacts to this event by re-reading the lists, so the payload only has to
    name the goal.
    """
    try:
        await ctx.emit("goal.state", {"goal": goal})
    except Exception:  # noqa: BLE001 - a failed push must not fail the command
        logger.warning("goal.state broadcast failed", exc_info=True)
        return

async def goal_advance(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.goals is None:
        return make_error("unavailable", "goals not initialized")
    gid = str(envelope.payload.get("goal_id", ""))
    goal = await ctx.goals.advance_goal(gid)
    if goal is None:
        return make_error("goal_error", "not found")
    await _broadcast_goal(ctx, goal)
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
    await _broadcast_goal(ctx, goal)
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
    await _broadcast_goal(ctx, goal)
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
    await _broadcast_goal(ctx, goal)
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


async def autonomy_reconcile(ctx: Any, envelope: Envelope) -> Envelope:
    """Resolve stranded ``unknown`` holds: the human half of the budget design.

    ``mark_unknown`` (a timeout, a crash, a cancel mid-flight) deliberately keeps
    charging for the doubt rather than assuming a dispatched call was free. The
    design's other half is that a *human* later decides what was really spent --
    and that half had no entrance: ``ActivityBudgetStore.reconcile`` had no
    production caller and no command, so every interrupted step permanently
    consumed budget. Four unclean restarts were enough to take the background
    budget from 5 to 1 with nothing in the product able to restore it.

    ``attempt_id`` reconciles one attempt; ``all`` reconciles every stranded hold
    of the current period. ``charged_units`` is the human's answer about what was
    actually billed; omitting a dimension means "nothing was charged for it",
    which is the honest reading for a step that never got a response.

    ``scope`` selects which budget: ``autonomy`` (default) or ``chat``. The chat
    scope has the same shape and the same hole -- ``_mark_chat_request_unknown``
    is called when a streaming reply is cancelled or times out (runs.py), and
    nothing could clear it, so cancelling long replies silently ate the day's
    chat budget. Chat holds are scoped to the local day, so they stop counting at
    the rollover, but they are never cleaned up and the user cannot see them.

    This does not decide anything on the user's behalf: it is a write entrance,
    exactly like ``autonomy.configure``.
    """

    ledger = ctx.autonomy_ledger
    if ledger is None:
        return make_error("unavailable", "autonomy budget ledger not initialized")
    # 写成功之后要用 policy 构造状态载荷：先挡住，免得用户看到「命令失败」而
    # 核对其实已经写进账本。
    if ctx.steps is None or ctx.autonomy_policy is None:
        return make_error(
            "unavailable", "autonomy policy not captured; run through the app factory"
        )

    # Which budget. One ledger holds both scopes (app.py: `chat_budget = budget`),
    # so this selects the scope key, not a different store. A look-up through
    # `ctx.chat_budget` would be dead code -- the two attributes are the same
    # object -- and an untestable branch is worse than none, so there is none.
    scope = str(envelope.payload.get("scope") or "autonomy")
    if scope not in RECONCILABLE_SCOPES:
        return make_error(
            "invalid_request",
            f"scope must be one of {', '.join(sorted(RECONCILABLE_SCOPES))}",
        )

    # Read from the module that owns them instead of restating the three names
    # here, so a fourth dimension in the ledger cannot be rejected by this
    # validator. Function-local, matching how this module already reaches
    # `sora.application.activity_autonomy`.
    from sora.application.activity_budget import BUDGET_DIMENSIONS

    raw_charged = envelope.payload.get("charged_units") or {}
    if not isinstance(raw_charged, dict):
        return make_error("invalid_request", "charged_units must be an object")
    charged: dict[str, int] = {}
    for dimension, value in raw_charged.items():
        if dimension not in BUDGET_DIMENSIONS:
            return make_error(
                "invalid_request", f"unknown budget dimension {dimension!r}"
            )
        # bool 是 int 的子类、float 会被静默截断、"12" 也能通过 int()：这些都是
        # 直接写账本的入口，少记或多记真实费用不能靠类型宽松来兜。
        if isinstance(value, bool) or not isinstance(value, int):
            return make_error(
                "invalid_request", f"charged_units[{dimension}] must be an integer"
            )
        amount = value
        if amount < 0:
            return make_error(
                "invalid_request", "charged_units cannot be negative"
            )
        charged[dimension] = amount

    reconcile_all = bool(envelope.payload.get("all"))
    attempt_id = envelope.payload.get("attempt_id")
    if not reconcile_all and not attempt_id:
        return make_error(
            "invalid_request", "attempt_id is required unless all=true"
        )

    # Which period. Defaults to the current one, which is what the budget is
    # measured against. `"*"` spans every period: rows from an earlier day stop
    # counting at the rollover, so nothing forces anyone to clear them, and
    # before this they could not be reached at all -- `stranded()` only ever
    # looked at today, so `all: true` answered successfully while yesterday's
    # rows stayed behind forever.
    raw_period = envelope.payload.get("period_id")
    period = str(raw_period) if raw_period else None
    if period is not None and period != "*":
        # A caller may name a specific day, but it must look like one of ours
        # rather than an arbitrary string that quietly matches nothing.
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", period):
            return make_error(
                "invalid_request",
                'period_id must be YYYY-MM-DD, "*", or omitted',
            )

    try:
        stranded = await ledger.stranded(scope=scope, period_id=period)
        targets = (
            [str(entry["attempt_id"]) for entry in stranded]
            if reconcile_all
            else [str(attempt_id)]
        )
        # A named attempt that is not actually stranded is a refusal, not a
        # silent no-op: reporting success for a typo would leave the hold in
        # place while telling the user it was cleared.
        if not reconcile_all:
            known = {str(entry["attempt_id"]) for entry in stranded}
            if str(attempt_id) not in known:
                return make_error(
                    "not_found", f"no stranded hold for attempt {attempt_id}"
                )
        for target in targets:
            await ledger.reconcile(
                attempt_id=target,
                charged_units=charged,
                note=str(envelope.payload.get("note") or "") or "user reconciled",
            )
    except Exception:  # noqa: BLE001 - reported as a command failure, with context
        logger.exception("autonomy.reconcile failed")
        return make_error("internal_error", "command failed")

    status = await _autonomy_status_payload(ctx)
    status["reconciled"] = targets
    status["reconciled_scope"] = scope
    # Which periods were addressed. Echoed so a caller can tell "cleared today"
    # from "cleared everything" -- the ambiguity is what let orphans persist.
    status["reconciled_periods"] = sorted({str(e["period_id"]) for e in stranded}) if (
        reconcile_all and period == "*"
    ) else ([period] if period and period != "*" else None)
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
        logger.warning("care offer needs feedback skipped", exc_info=True)


async def initiative_list(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.initiatives is None:
        return make_error("unavailable", "initiatives not initialized")
    items = await ctx.initiatives.list_proposed()
    # The decided ones travel with the same answer: a proposal the user already
    # handled must not vanish from the surface (it is still in the store, but the
    # panel had nothing to show for it).
    decided = await ctx.initiatives.list_decided()
    payload: dict[str, Any] = {"candidates": items, "decided": decided}
    # P-244: why she stayed quiet rides the same answer. Without it the panel
    # could only show what she said, so "she said nothing today" had no
    # surface at all -- the empty list meant everything and therefore nothing.
    speaker = ctx.initiative_speaker
    # 读不出来就让这次读取失败：把「她为什么没开口」或「开口模式」静默省掉，
    # 面板只会显示一张空的沉默卡或一排没有选中的模式芯片，看起来像正常的空态。
    # 方法本身可选（hasattr），方法抛出说明真出了问题，不在这里吞掉。
    if speaker is not None and hasattr(speaker, "silence_report"):
        payload["silence"] = await speaker.silence_report()
    # 开口模式与「本会说什么」（Super-agent record-only 借题）。只搬读数键：
    # 整份并入会让 would_report 将来新增的、与 candidates / decided / silence
    # 同名的键静默覆盖列表主载荷。
    if speaker is not None and hasattr(speaker, "would_report"):
        would = await speaker.would_report()
        if isinstance(would, dict):
            if "mode" in would:
                payload["mode"] = would["mode"]
            if "would" in would:
                payload["would"] = would["would"]
    return make_conversation_event("initiative.state", payload)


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
        # Deliberately a bare int() and not `bounded_int`: the consumer only asks
        # `pending_tools > 0` (initiative.py:63), so any value, however large or
        # negative, produces the same "busy" answer. There is no scan size to
        # bound, and a ValueError here would be an internal_error for a malformed
        # request -- so the cast is wrapped instead, mapping garbage to "some
        # tools pending", which is what the caller meant.
        pending_tools=(
            int(envelope.payload.get("pending_tools", 0))
            if str(envelope.payload.get("pending_tools", 0)).lstrip("-").isdigit()
            else 1
        ),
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


async def initiative_mode_set(ctx: Any, envelope: Envelope) -> Envelope:
    speaker = ctx.initiative_speaker
    if speaker is None:
        return make_error("unavailable", "initiative speaker not initialized")
    try:
        mode = await speaker.set_mode(str(envelope.payload.get("mode", "")))
    except ValueError as exc:
        return make_error("invalid_request", str(exc))
    # fail-soft 与 initiative_list 同规：模式已经落库，可见面读不出来时不该
    # 把这次写报成失败（否则壳的 catch 不刷新，面板停在旧模式上）。
    report: dict[str, Any] = {"mode": mode, "would": []}
    if hasattr(speaker, "would_report"):
        try:
            would = await speaker.would_report()
            # 只取读数键：将来 would_report 多出的键不许悄悄混进
            # initiative.mode.set 的回包（那是 initiative.list 的形状）。
            if isinstance(would, dict) and "would" in would:
                report["would"] = would["would"]
        except Exception:  # noqa: BLE001 - 写已生效，读不出来的面板下次 snapshot 再来
            logger.warning("initiative would report skipped", exc_info=True)
    return make_conversation_event("initiative.state", report)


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
    CommandType.AUTONOMY_RECONCILE: autonomy_reconcile,
    CommandType.INITIATIVE_LIST: initiative_list,
    CommandType.INITIATIVE_ARBITRATE: initiative_arbitrate,
    CommandType.INITIATIVE_DECIDE: initiative_decide,
    CommandType.INITIATIVE_MODE_SET: initiative_mode_set,
}
