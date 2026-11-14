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
    from sora.presence.mood_vocab import mood_if_current, mood_weather

    suggested = presentation_from_mood(mood_if_current(mood))
    return make_conversation_event(
        "emotion.state",
        {
            "episodes": episodes,
            # The raw row: this IS the stored fact, and a reader asking for it should
            # see it as stored. The suggestion below is the "now"-shaped half, so it
            # is the one that must go quiet when the row is old (P-338).
            "mood": mood,
            "suggested_presentation": suggested,
            # 三档天气（Starlit 借题）：与 suggested_presentation 同一个「现在」
            # 判定，陈旧行两者一起安静。
            "weather": mood_weather(suggested),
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


#: A nickname is a name, not a sentence. Sixteen CJK characters is already a
#: long pet name; a longer string is almost always a paste accident.
CALL_NAME_MAX_CHARS = 16


async def relationship_call_name_get(ctx: Any, envelope: Envelope) -> Envelope:
    """How she calls the person right now (audit G-03's last piece).

    Read through the SAME resolver the prompt uses, so the setting cannot drift
    from what she says: explicit name facts (from chat or from this setting)
    outrank the onboarding nickname, and a forgotten name falls back to it.
    """

    if ctx.cognition is None:
        return make_error("unavailable", "cognition not initialized")
    fallback = None
    if ctx.onboarding is not None:
        try:
            fallback = (await ctx.onboarding.snapshot()).nickname
        except Exception:  # noqa: BLE001 - fallback is optional, not required
            fallback = None
    name = await ctx.cognition.prompt_nickname(fallback)
    return make_conversation_event("relationship.call_name", {"name": name})


async def relationship_call_name_set(ctx: Any, envelope: Envelope) -> Envelope:
    """Set how she calls the person, writing a real name fact.

    The setting does not keep its own copy: it appends one evidence row ("the
    person chose this name in settings") and upserts the same name assertion the
    chat path writes. That is why a later 「叫我小策」 in conversation still
    wins -- there is one source of truth, not two.
    """

    if ctx.cognition is None:
        return make_error("unavailable", "cognition not initialized")
    raw = str(envelope.payload.get("name", ""))
    name = " ".join(raw.split()).strip("「」\"'“”")
    if not name:
        return make_error("invalid_name", "称呼不能为空")
    if len(name) > CALL_NAME_MAX_CHARS:
        return make_error("invalid_name", f"称呼最多 {CALL_NAME_MAX_CHARS} 个字")
    if any(ord(ch) < 32 for ch in name):
        return make_error("invalid_name", "称呼里不能有控制字符")
    evidence = await ctx.cognition.append_evidence(
        content=f"用户在设置里把称呼改成「{name}」",
        source="user_setting",
        kind="user_setting",
    )
    await ctx.cognition.upsert_assertion(
        subject="user",
        predicate="name",
        object=name,
        source_evidence_id=evidence,
        confidence=1.0,
    )
    resolved = await ctx.cognition.prompt_nickname(name)
    return make_conversation_event(
        "relationship.call_name", {"name": resolved, "set": name}
    )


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
            # P-218: ask for one more than we show, so "there were more" is a fact.
            # Same shape as memory.search (P-217): a capped list that says nothing is the
            # one kind of truncation a person hits without warning.
            res = await ctx.identity.history(limit=limit + 1)
            more = len(res) > limit
            res = res[:limit]
            return make_conversation_event(
                "identity.state",
                {"history": res, "more": more, "shown": len(res)},
            )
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
    CommandType.RELATIONSHIP_CALL_NAME_GET: relationship_call_name_get,
    CommandType.RELATIONSHIP_CALL_NAME_SET: relationship_call_name_set,
    CommandType.IDENTITY_GET: identity_get,
    CommandType.IDENTITY_SNAPSHOT: identity_snapshot,
    CommandType.IDENTITY_DRIFT: identity_drift,
    CommandType.IDENTITY_HISTORY: identity_history,
    CommandType.IDENTITY_COMPARE: identity_history,
    CommandType.IDENTITY_REVERT: identity_history,
}
