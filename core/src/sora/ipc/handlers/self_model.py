"""Her own state: emotion, mood, relationship and identity evolution.

Moved verbatim from server.py's if-chain (architecture-evolution §A2, R1).
"""

from __future__ import annotations

import logging
from typing import Any

from sora.ipc.handlers.payload import MAX_VERSION, bounded_int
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
            # Bounded: `history` puts its limit straight into `LIMIT :lim`, and a
            # bare int() here raised ValueError on {"limit": "abc"}. The try below
            # did catch it, but as `identity_error: invalid literal ...` -- an
            # exception message instead of a request-shaped answer.
            limit, error = bounded_int(envelope.payload, "limit", default=20)
            if error is not None:
                return error
            res = await ctx.identity.history(limit=limit)
            return make_conversation_event("identity.state", {"history": res})
        if envelope.type == CommandType.IDENTITY_COMPARE:
            # Version numbers: validated for message quality, not for scan size
            # (a version is a primary-key lookup, so there is nothing to bound
            # for cost). Before this, `{"from_version": "abc"}` answered with
            # `identity_error: invalid literal for int() with base 10: 'abc'` --
            # an exception message instead of a request-shaped one. The `or 0`
            # fallback is kept: 0 means "not given", and the store answers
            # "identity version not found" for it, which is the real answer.
            from_version, error = bounded_int(
                envelope.payload, "from_version", default=0, minimum=0,
                maximum=MAX_VERSION,
            )
            if error is not None:
                return error
            to_version, error = bounded_int(
                envelope.payload, "to_version", default=0, minimum=0,
                maximum=MAX_VERSION,
            )
            if error is not None:
                return error
            res = await ctx.identity.compare(
                from_version=from_version,
                to_version=to_version,
            )
            return make_conversation_event("identity.state", {"comparison": res})
        target_version, error = bounded_int(
            envelope.payload, "target_version", default=0, minimum=0,
            maximum=MAX_VERSION,
        )
        if error is not None:
            return error
        res = await ctx.identity.revert(
            target_version=target_version,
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
