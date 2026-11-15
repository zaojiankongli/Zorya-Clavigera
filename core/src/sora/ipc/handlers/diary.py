"""Her diary (audit G-09): the read half over IPC.

The Core half owns storage and the once-a-day rule; this module only exposes
what is stored. No command here writes an entry -- the writer runs from the
autonomy heartbeat, because a diary page is something she writes, not something
the UI asks for.
"""

from __future__ import annotations

import logging
from typing import Any

from sora.protocol import CommandType, Envelope, make_conversation_event, make_error

logger = logging.getLogger(__name__)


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


async def diary_get(ctx: Any, envelope: Envelope) -> Envelope:
    """P-191: one day, by its date, so a person can re-read a particular page."""

    if ctx.diary is None:
        return make_error("unavailable", "diary not initialized")
    try:
        entry = await ctx.diary.entry_for(str(envelope.payload.get("day", "")))
    except ValueError as exc:
        return make_error("diary_error", str(exc))
    return make_conversation_event("diary.state", {"entry": entry})


async def diary_write(ctx: Any, envelope: Envelope) -> Envelope:
    """P-244: write today's page now, on the person's request.

    The heartbeat writes it on its own clock; this is the door for I want it now.
    Offline that page is the day as a record (P-209) -- not her prose, and it says so.
    """

    writer = getattr(ctx, "diary_writer", None)
    if writer is None:
        return make_error("unavailable", "diary writer not initialized")
    try:
        entry = await writer.maybe_write()
    except Exception as exc:  # noqa: BLE001 - a page nobody asked for is not a failure
        # 这一条是用户刚刚点的「现在写」，失败要能追；返回的错误码让壳说中文，
        # 原文留作技术细节。
        logger.warning("diary: requested page write failed", exc_info=True)
        return make_error("diary_error", str(exc))
    return make_conversation_event(
        "diary.state",
        {
            "written": entry is not None,
            "entry": entry,
            "kind": (entry or {}).get("source_kind"),
        },
    )


HANDLERS: dict[Any, Any] = {
    CommandType.DIARY_TODAY: diary_today,
    CommandType.DIARY_RECENT: diary_recent,
    CommandType.DIARY_GET: diary_get,
    CommandType.DIARY_WRITE_NOW: diary_write,
}


