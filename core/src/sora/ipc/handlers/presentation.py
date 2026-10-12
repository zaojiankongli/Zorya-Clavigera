"""Semantic presentation state commands.

Moved verbatim from server.py's if-chain (architecture-evolution §A2, R1).
"""

from __future__ import annotations

import logging
from typing import Any

from sora.presence.presentation import default_presentation
from sora.protocol import (
    CommandType,
    Envelope,
    make_error,
    make_presentation_state,
)

logger = logging.getLogger(__name__)


async def presentation_set(ctx: Any, envelope: Envelope) -> Envelope:
    try:
        ctx.presentation = ctx.presentation.apply_patch(dict(envelope.payload))
    except ValueError as exc:
        return make_error("presentation_error", str(exc))
    return make_presentation_state(ctx.presentation.to_payload())


async def presentation_reset(ctx: Any, envelope: Envelope) -> Envelope:
    ctx.presentation = default_presentation(renderer=ctx.presentation.renderer)
    return make_presentation_state(ctx.presentation.to_payload())


async def presentation_get(ctx: Any, envelope: Envelope) -> Envelope:
    return make_presentation_state(ctx.presentation.to_payload())


HANDLERS = {
    CommandType.PRESENTATION_SET: presentation_set,
    CommandType.PRESENTATION_RESET: presentation_reset,
    CommandType.PRESENTATION_GET: presentation_get,
}
