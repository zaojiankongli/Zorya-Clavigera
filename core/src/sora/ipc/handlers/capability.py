"""Capability-domain commands (two-level registration, plan §7).

Moved verbatim from server.py's if-chain (architecture-evolution §A2).
"""

from __future__ import annotations

from typing import Any

from sora.protocol import (
    CommandType,
    Envelope,
    make_conversation_event,
    make_error,
)


async def capabilities_list(ctx: Any, _envelope: Envelope) -> Envelope:
    if ctx.capability_catalog is None:
        return make_error("unavailable", "capability catalog not assembled")
    return make_conversation_event(
        "cognition.state",
        {
            "capabilities": ctx.capability_catalog.overview(),
            "selected_faces": dict(ctx.selected_faces),
        },
    )


HANDLERS = {
    CommandType.CAPABILITIES_LIST: capabilities_list,
}
