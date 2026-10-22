"""Her diary (audit G-09): the read half over IPC.

The Core half owns storage and the once-a-day rule; this module only exposes
what is stored. No command here writes an entry -- the writer runs from the
autonomy heartbeat, because a diary page is something she writes, not something
the UI asks for.
"""

from __future__ import annotations

from typing import Any

from sora.protocol import CommandType, Envelope, make_conversation_event, make_error


async def diary_today(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.diary is None:
        return make_error("unavailable", "diary not initialized")
    entry = await ctx.diary.today()
    return make_conversation_event("diary.state", {"entry": entry})


async def diary_recent(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.diary is None:
        return make_error("unavailable", "diary not initialized")
    raw_limit = envelope.payload.get("limit", 10)
    try:
        limit = int(raw_limit)
    except (TypeError, ValueError):
        limit = 10
    entries = await ctx.diary.recent(limit=limit)
    return make_conversation_event("diary.state", {"entries": entries})


HANDLERS: dict[Any, Any] = {
    CommandType.DIARY_TODAY: diary_today,
    CommandType.DIARY_RECENT: diary_recent,
}
