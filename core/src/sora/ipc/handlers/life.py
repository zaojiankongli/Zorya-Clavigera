"""Life-domain commands (companion-life-slice §1.3).

Moved verbatim from server.py's if-chain (architecture-evolution §A2,
migration discipline: move only). Guards, error codes and payloads are
byte-identical to the original branches.
"""

from __future__ import annotations

import logging
from typing import Any

from sora.ipc.handlers.payload import bounded_int
from sora.protocol import (
    CommandType,
    Envelope,
    make_conversation_event,
    make_error,
)

logger = logging.getLogger(__name__)


async def life_status(ctx: Any, _envelope: Envelope) -> Envelope:
    # The derived phase is a pure function of the local clock plus the
    # stored override -- never raises, always answers something.
    if ctx.companion_life is None:
        return make_error("unavailable", "companion life not initialized")
    from sora.ipc.handlers import now_local

    now = now_local()
    status = await ctx.companion_life.status(now)
    # her-day slice: what she actually did today, from the day record. The
    # card shows it when it exists; a missing record is an empty list rather
    # than an error -- an empty day is honestly empty.
    if ctx.life_day is not None:
        try:
            status["today"] = await ctx.life_day.today(now, limit=20)
            # P-187: the TRUE count of today, not the length of the slice above. The
            # card computes 「还有 N 条」 from this; using len(status["today"]) made a
            # ten-entry day report "1 more" (measured while reviewing P-157/P-158).
            status["today_total"] = await ctx.life_day.count_today(now)
        except Exception:  # noqa: BLE001 - the card answers even if the record hiccups
            status["today"] = []
            status["today_total"] = 0
    # The questions she is still holding (P-50/P-51): read back from the lines
    # SHE wrote in her own reading notes. Fail-soft: her state is still worth
    # showing when the reading side cannot be read.
    activity = getattr(ctx, "activity", None)
    if activity is not None:
        try:
            status["questions"] = await activity.open_questions(owner="companion")
        except Exception:  # noqa: BLE001 - a broken read means no questions
            status["questions"] = []
    # The creations she has not finished (P-56): read back from her OWN
    # half-written drafts, never composed here. Fail-soft like the questions
    # above: her state is still worth showing when the private space cannot
    # be read.
    inner = getattr(ctx, "inner", None)
    if inner is not None:
        try:
            status["impulses"] = await inner.creative_impulses()
        except Exception:  # noqa: BLE001 - a broken read means no impulses
            status["impulses"] = []
    return make_conversation_event("life.state", {"life": status})


async def life_override_set(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.companion_life is None:
        return make_error("unavailable", "companion life not initialized")
    kind = str(envelope.payload.get("kind", "")).strip()
    note = envelope.payload.get("note")
    days_raw = envelope.payload.get("days")
    from datetime import timedelta as _td

    from sora.ipc.handlers import now_local

    try:
        until = (
            now_local() + _td(days=float(days_raw))
            if days_raw not in (None, "")
            else None
        )
        status = await ctx.companion_life.set_override(
            kind=kind,
            note=str(note) if note else None,
            until=until,
        )
    except ValueError as exc:
        return make_error("life_error", str(exc))
    return make_conversation_event("life.state", {"life": status})


async def life_override_clear(ctx: Any, _envelope: Envelope) -> Envelope:
    if ctx.companion_life is None:
        return make_error("unavailable", "companion life not initialized")
    status = await ctx.companion_life.clear_override()
    # Deferred reply: "I'm done being busy" is the moment the parked messages
    # come due. Delivery is best-effort -- clearing must answer regardless.
    if ctx.runs is not None:
        try:
            await ctx.runs.flush_deferred()
        except Exception:  # noqa: BLE001 - the pump retries what this misses
            logger.debug("deferred delivery after clear_override failed", exc_info=True)
    return make_conversation_event("life.state", {"life": status})


async def life_workday_set(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.companion_life is None:
        return make_error("unavailable", "companion life not initialized")
    try:
        status = await ctx.companion_life.set_workday(
            start=str(envelope.payload.get("start", "")),
            end=str(envelope.payload.get("end", "")),
        )
    except ValueError as exc:
        return make_error("life_error", str(exc))
    return make_conversation_event("life.state", {"life": status})


async def life_interest_add(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.companion_life is None:
        return make_error("unavailable", "companion life not initialized")
    try:
        created = await ctx.companion_life.add_interest(
            label=str(envelope.payload.get("label", "")),
            kind=str(envelope.payload.get("kind", "hobby")),
            note=envelope.payload.get("note"),
        )
    except ValueError as exc:
        return make_error("life_error", str(exc))
    from sora.ipc.handlers import now_local

    status = await ctx.companion_life.status(now_local())
    return make_conversation_event("life.state", {"life": status, "added": created})


async def life_interest_remove(ctx: Any, envelope: Envelope) -> Envelope:
    """P-170: the other half of add. Answers whether the id was really there."""

    if ctx.companion_life is None:
        return make_error("unavailable", "companion life not initialized")
    try:
        removed = await ctx.companion_life.remove_interest(
            str(envelope.payload.get("id", ""))
        )
    except ValueError as exc:
        return make_error("life_error", str(exc))
    # Local import, like the sibling handlers: sora.ipc.handlers imports this
    # module, so a module-level import would be circular.
    from sora.ipc.handlers import now_local

    status = await ctx.companion_life.status(now_local())
    return make_conversation_event(
        "life.state", {"life": status, "removed": removed}
    )


async def life_interest_touch(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.companion_life is None:
        return make_error("unavailable", "companion life not initialized")
    touched = await ctx.companion_life.touch_interest(
        label=str(envelope.payload.get("label", ""))
    )
    # A shared-life topic touched feeds curiosity (needs-signal-slice §2);
    # best-effort -- the touch stands even if the signal write fails.
    if touched and getattr(ctx, "needs", None) is not None:
        try:
            from sora.ipc.handlers import now_local

            await ctx.needs.apply_event(
                deltas={"curiosity": 0.03},
                source="interest_touched",
                now_iso=now_local().isoformat(),
            )
        except Exception:  # noqa: BLE001
            pass
    return make_conversation_event("life.state", {"touched": touched})


async def needs_get(ctx: Any, _envelope: Envelope) -> Envelope:
    """Bands + trend only; the shell never receives raw levels."""
    if getattr(ctx, "needs", None) is None:
        return make_error("unavailable", "needs not initialized")
    view = await ctx.needs.view()
    return make_conversation_event("needs.state", view)


async def agenda_view(ctx: Any, _envelope: Envelope) -> Envelope:
    """The plan card: open commitments and undecided next steps (§7)."""
    if getattr(ctx, "agenda", None) is None:
        return make_error("unavailable", "agenda not initialized")
    from sora.ipc.handlers import now_local

    view = await ctx.agenda.view(now=now_local())
    return make_conversation_event("agenda.state", view)


async def agenda_sweep(ctx: Any, _envelope: Envelope) -> Envelope:
    """Close commitments that aged past the grace window (§7).

    The user-visible exit for the sweep: the heartbeat is off by default, so
    without this the expiry would only ever run in tests. Returns the closed
    ids -- a miss the user can see, not one that vanishes.
    """
    if getattr(ctx, "agenda", None) is None:
        return make_error("unavailable", "agenda not initialized")
    from sora.ipc.handlers import now_local

    expired = await ctx.agenda.expire_overdue(now=now_local())
    return make_conversation_event("agenda.state", {"expired": expired, "swept": len(expired)})


async def energy_get(ctx: Any, _envelope: Envelope) -> Envelope:
    """Bands only; the shell never receives raw levels or floats (§8)."""
    if getattr(ctx, "energy", None) is None:
        return make_error("unavailable", "energy not initialized")
    from sora.application.activity_budget import BUDGET_DIMENSIONS

    view = await ctx.energy.load_view()
    # The autonomy ledger's remainder is a separate read: `autonomy_ledger` is
    # the STORE (what has been spent), while the limits come from the step
    # runtime -- a property, not a method (activity_execution.py:471) -- and it
    # is the same object the executor measures against, so the number here and
    # the number enforced cannot drift. None when no budget is configured: no
    # invented denominator.
    #
    # These two used to be confused: this passed `autonomy_budget` (the caps)
    # into the store position, so `.snapshot()` raised AttributeError, the
    # store's fail-soft catch turned it into None, and `background_budget` was
    # None in every build.
    budget = getattr(ctx, "autonomy_ledger", None)
    limits = None
    steps = getattr(ctx, "steps", None)
    if steps is not None:
        limits = getattr(steps, "budget_limits", None)
    view["background_budget"] = await ctx.energy.background_budget_view(
        budget, limits, BUDGET_DIMENSIONS
    )
    return make_conversation_event("energy.state", view)


async def presence_report(ctx: Any, envelope: Envelope) -> Envelope:
    """One screen-presence heartbeat (P-134).

    The payload is {`window`: "main"|"float", `visible`: bool}. Answering with
    the measured stretch keeps the shell from keeping a second copy of the
    number -- and the number is what the initiative speaker reads, never the
    raw heartbeat.
    """

    store = getattr(ctx, "presence", None)
    if store is None:
        return make_error("unavailable", "presence not initialized")
    from sora.ipc.handlers import now_local

    window = str(envelope.payload.get("window") or "")
    visible = bool(envelope.payload.get("visible"))
    now = now_local()
    if not store.report(window, visible=visible, now=now):
        return make_error("invalid_request", f"unknown window: {window}")
    return make_conversation_event(
        "presence.state",
        {
            "window": window,
            "visible": visible,
            "continuous_minutes": store.continuous_minutes(now),
        },
    )


async def presence_status(ctx: Any, _envelope: Envelope) -> Envelope:
    """Read what Core currently measures about screen presence (P-137).

    The report command alone made the signal write-only: no surface and no
    journey could check that a heartbeat ever arrived, so a shell that silently
    stopped reporting would look exactly like a person who never opened the
    window. This read is content-free (window names, a whole-minute count).
    """

    store = getattr(ctx, "presence", None)
    if store is None:
        return make_error("unavailable", "presence not initialized")
    from sora.ipc.handlers import now_local

    now = now_local()
    return make_conversation_event(
        "presence.state",
        {
            "windows": list(store.windows_seen(now)),
            "continuous_minutes": store.continuous_minutes(now),
            "now": now.isoformat(),
        },
    )


async def user_presence_get(ctx: Any, _envelope: Envelope) -> Envelope:
    """用户显式声明的在场状态（Starlit 借题）。"""
    store = getattr(ctx, "user_presence", None)
    if store is None:
        return make_error("unavailable", "user presence not initialized")
    return make_conversation_event("user_presence.state", {"status": await store.get()})


async def user_presence_set(ctx: Any, envelope: Envelope) -> Envelope:
    store = getattr(ctx, "user_presence", None)
    if store is None:
        return make_error("unavailable", "user presence not initialized")
    status = str(envelope.payload.get("status", "")).strip()
    try:
        saved = await store.set(status)
    except ValueError as exc:
        return make_error("invalid_request", str(exc))
    return make_conversation_event("user_presence.state", {"status": saved})


def _curiosity_origin(row: dict[str, Any]) -> str:
    """P-239: person when the question came from the person, else her.

    A queue that cannot say whose idea a question was reads like one voice.
    """
    source = str(row.get("source") or "")
    # P-240: the stored kind wins; the source text is only a fallback for rows
    # written before the column existed.
    kind = str(row.get("origin_kind") or "")
    if kind in ("her", "person"):
        return kind
    return "person" if source == "person" else "her"


#: P-242: which rule produced a question, in words the panel can print.
CURIOSITY_REASONS = {
    "derived:goal_paused": "因为那个目标搁了几天",
    "derived:ritual_missed": "因为那个仪式错过了",
}


def _curiosity_reason(row: dict[str, Any]) -> str | None:
    """P-242: the rule behind the question, or None when there was no rule.

    P-240 made whose idea it was a fact; this is the next question a person
    asks: why then. Only rules are named -- a question the person typed has
    no rule, and inventing one would be a lie about their own thought.
    """
    if _curiosity_origin(row) == "person":
        return None
    return CURIOSITY_REASONS.get(str(row.get("source") or ""))


async def curiosity_list(ctx: Any, envelope: Envelope) -> Envelope:
    """P-203: the questions she is holding, oldest first."""

    if ctx.curiosity is None:
        return make_error("unavailable", "curiosity not initialized")
    limit, error = bounded_int(envelope.payload, "limit", default=20)
    if error is not None:
        return error
    rows = await ctx.curiosity.list_open(limit=limit)
    # P-239: whose idea was it. The row carries `source` (a producer rule id or
    # "person"); the panel should not have to parse that string, so the ORIGIN
    # is decided here, once.
    rows = [
        {
            **row,
            "origin": _curiosity_origin(row),
            "origin_reason": _curiosity_reason(row),
        }
        for row in rows
    ]
    total = await ctx.curiosity.count_open()
    # P-213: the OTHER half. A queue that only shows what is still open hides the two
    # decisions the person already made -- "she asked it" and "I said not now" are the
    # record of a conversation, not noise.
    decided = await ctx.curiosity.list_decided(limit=10)
    decided_total = await ctx.curiosity.count_decided()
    # P-207: say when the sweep last ran, or that it has not run at all. A queue that
    # is empty because autonomy is off must not read the same as "she has nothing to
    # ask" -- the person would be looking at an idle surface and calling it agreement.
    sweep = getattr(ctx, "curiosity_sweep", None)
    last_run = getattr(sweep, "last_run_at", None) if sweep is not None else None
    sweep_info = {
        "at": last_run.isoformat() if last_run is not None else None,
        "added": int(getattr(sweep, "last_added", 0)) if sweep is not None else 0,
    }
    # P-187/P-188 discipline: the count comes from the store, never from the slice.
    return make_conversation_event(
        "curiosity.state",
        {
            "questions": rows,
            "total": total,
            "sweep": sweep_info,
            "decided": decided,
            "decided_total": decided_total,
        },
    )


async def curiosity_add(ctx: Any, envelope: Envelope) -> Envelope:
    """Queue one question. The producer is her own step path; this is the door it uses."""

    if ctx.curiosity is None:
        return make_error("unavailable", "curiosity not initialized")
    try:
        # P-240: the KIND is a parameter, not something the caller can forget:
        # a question arriving through this door came from the person.
        row = await ctx.curiosity.add(
            text_=str(envelope.payload.get("text", "")),
            source=str(envelope.payload.get("source", "")),
            origin_kind=str(envelope.payload.get("origin_kind") or "person"),
        )
    except ValueError as exc:
        return make_error("invalid_request", str(exc))
    return make_conversation_event("curiosity.state", {"question": row})


async def curiosity_decide(ctx: Any, envelope: Envelope) -> Envelope:
    """She asked it, or the person said not now. Only an OPEN row can be decided."""

    if ctx.curiosity is None:
        return make_error("unavailable", "curiosity not initialized")
    cid = str(envelope.payload.get("curiosity_id", ""))
    if not cid:
        return make_error("invalid_request", "curiosity_id is required")
    row = await ctx.curiosity.decide(cid, ask=bool(envelope.payload.get("ask", True)))
    if row is None:
        return make_error("not_found", "no open question with that id")
    return make_conversation_event("curiosity.state", {"question": row})


async def curiosity_sweep(ctx: Any, _envelope: Envelope) -> Envelope:
    """P-204: let the producer derive the questions this moment justifies.

    Idempotent: a sweep that finds nothing new adds nothing. The reply says how many
    were added and what they are, so a caller can tell "nothing to ask" from "did not
    run".
    """

    if ctx.curiosity is None or ctx.curiosity_producer is None:
        return make_error("unavailable", "curiosity not initialized")
    added = await ctx.curiosity_producer.sweep()
    return make_conversation_event(
        "curiosity.state", {"added": len(added), "questions": added}
    )


HANDLERS = {
    CommandType.CURIOSITY_LIST: curiosity_list,
    CommandType.CURIOSITY_SWEEP: curiosity_sweep,
    CommandType.CURIOSITY_ADD: curiosity_add,
    CommandType.CURIOSITY_DECIDE: curiosity_decide,
    CommandType.LIFE_STATUS: life_status,
    CommandType.PRESENCE_REPORT: presence_report,
    CommandType.PRESENCE_STATUS: presence_status,
    CommandType.USER_PRESENCE_GET: user_presence_get,
    CommandType.USER_PRESENCE_SET: user_presence_set,
    CommandType.LIFE_OVERRIDE_SET: life_override_set,
    CommandType.LIFE_OVERRIDE_CLEAR: life_override_clear,
    CommandType.LIFE_WORKDAY_SET: life_workday_set,
    CommandType.LIFE_INTEREST_ADD: life_interest_add,
    CommandType.LIFE_INTEREST_REMOVE: life_interest_remove,
    CommandType.LIFE_INTEREST_TOUCH: life_interest_touch,
    CommandType.NEEDS_GET: needs_get,
    CommandType.AGENDA_VIEW: agenda_view,
    CommandType.AGENDA_SWEEP: agenda_sweep,
    CommandType.ENERGY_GET: energy_get,
}
