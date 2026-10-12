"""Her own state: emotion, mood, relationship and identity evolution.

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


async def emotion_get(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.emotion is None:
        return make_error("unavailable", "emotion not initialized")
    episodes = await ctx.emotion.recent_emotions()
    mood = await ctx.emotion.current_mood()
    from sora.cognition.emotion import presentation_from_mood

    return make_conversation_event(
        "emotion.state",
        {
            "episodes": episodes,
            "mood": mood,
            "suggested_presentation": presentation_from_mood(mood),
        },
    )


async def mood_get(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.emotion is None:
        return make_error("unavailable", "emotion not initialized")
    mood = await ctx.emotion.current_mood()
    return make_conversation_event("emotion.state", {"mood": mood})


async def relationship_get(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.relationship is None:
        return make_error("unavailable", "relationship not initialized")
    rel = await ctx.relationship.relationship()
    return make_conversation_event("relationship.state", {"relationship": rel})


async def identity_get(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.relationship is None:
        return make_error("unavailable", "relationship not initialized")
    ident = await ctx.relationship.identity()
    return make_conversation_event("relationship.state", {"identity": ident})


async def identity_snapshot(ctx: Any, envelope: Envelope) -> Envelope:
    """Current identity version, read-only.

    Writing a version goes through identity.drift (detect_drift appends the
    version *and* audits the change); a raw write here would let a client
    change stance without the drift record.
    """
    if ctx.identity is None:
        return make_error("unavailable", "identity not initialized")
    return make_conversation_event("identity.state", {"snapshot": await ctx.identity.latest()})


async def identity_drift(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.identity is None:
        return make_error("unavailable", "identity not initialized")
    stance = str(envelope.payload.get("stance", ""))
    if not stance:
        return make_error("identity_error", "stance required")
    res = await ctx.identity.detect_drift(stance)
    return make_conversation_event("identity.state", res)


async def identity_history(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.identity is None:
        return make_error("unavailable", "identity not initialized")
    try:
        if envelope.type == CommandType.IDENTITY_HISTORY:
            raw_limit = envelope.payload.get("limit", 20)
            res = await ctx.identity.history(limit=int(raw_limit or 20))
            return make_conversation_event("identity.state", {"history": res})
        if envelope.type == CommandType.IDENTITY_COMPARE:
            res = await ctx.identity.compare(
                from_version=int(envelope.payload.get("from_version") or 0),
                to_version=int(envelope.payload.get("to_version") or 0),
            )
            return make_conversation_event("identity.state", {"comparison": res})
        res = await ctx.identity.revert(
            target_version=int(envelope.payload.get("target_version") or 0),
            note=str(envelope.payload.get("note", "")),
        )
        return make_conversation_event("identity.state", {"reverted": res})
    except (ValueError, TypeError) as exc:
        return make_error("identity_error", str(exc))


HANDLERS = {
    CommandType.EMOTION_GET: emotion_get,
    CommandType.MOOD_GET: mood_get,
    CommandType.RELATIONSHIP_GET: relationship_get,
    CommandType.IDENTITY_GET: identity_get,
    CommandType.IDENTITY_SNAPSHOT: identity_snapshot,
    CommandType.IDENTITY_DRIFT: identity_drift,
    CommandType.IDENTITY_HISTORY: identity_history,
    CommandType.IDENTITY_COMPARE: identity_history,
    CommandType.IDENTITY_REVERT: identity_history,
}
