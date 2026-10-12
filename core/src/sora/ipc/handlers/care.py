"""Care preferences and resources.

Moved verbatim from server.py's if-chain (architecture-evolution §A2, R1).
"""

from __future__ import annotations

import logging
from typing import Any

from sora.protocol import (
    CommandType,
    Envelope,
    make_conversation_event,
    make_error,
)

logger = logging.getLogger(__name__)


async def care_pref_list(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.care is None:
        return make_error("unavailable", "care not initialized")
    return make_conversation_event(
        "care.state",
        {
            "preferences": await ctx.care.list_preferences(),
            "boundary": ctx.care.non_dependency_prompt(),
        },
    )


async def care_resource_list(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.care is None:
        return make_error("unavailable", "care not initialized")
    region = envelope.payload.get("region")
    return make_conversation_event(
        "care.state",
        {"resources": await ctx.care.list_resources(str(region) if region else None)},
    )


HANDLERS = {
    CommandType.CARE_PREF_LIST: care_pref_list,
    CommandType.CARE_RESOURCE_LIST: care_resource_list,
}
