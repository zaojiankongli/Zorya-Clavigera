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
        patch = dict(envelope.payload)
        ctx.presentation = ctx.presentation.apply_patch(patch)
    except ValueError as exc:
        return make_error("presentation_error", str(exc))
    # P-317: an explicit emotion is the person taking the face over. From here on
    # her mood no longer moves it -- `presentation_from_mood` says it is "not a
    # replacement for user set", and this is what makes that true.
    if "emotion" in patch:
        ctx.presentation_emotion_pinned = True
    return make_presentation_state(ctx.presentation.to_payload())


async def presentation_reset(ctx: Any, envelope: Envelope) -> Envelope:
    ctx.presentation = default_presentation(renderer=ctx.presentation.renderer)
    # Back to "her face is hers": the next read derives it from her mood again.
    ctx.presentation_emotion_pinned = False
    return make_presentation_state(ctx.presentation.to_payload())


async def presentation_get(ctx: Any, envelope: Envelope) -> Envelope:
    """The face she should be wearing right now (P-317).

    Before this, `presentation.get` returned a static default: nothing in
    production ever called `presentation.set`, so `emotion` stayed "neutral" for
    the whole life of the app while Core computed a real mood every turn. The
    mapping existed (`presentation_from_mood`) and was used for the diary and for
    `emotion.get` -- whose `suggested_presentation` the shell never asked for.

    Read-time derivation rather than a write on the emotion path: the face has
    exactly one source (the mood), and a read cannot leave the two disagreeing.
    Best-effort by design -- a broken emotion read must not fail a get.
    """
    state = ctx.presentation
    if not getattr(ctx, "presentation_emotion_pinned", False) and ctx.emotion is not None:
        try:
            from sora.cognition.emotion import presentation_from_mood

            mood = await ctx.emotion.current_mood()
            state = state.driven_by_mood(presentation_from_mood(mood))
        except Exception:  # noqa: BLE001 - a mood read never fails the face
            # WARNING, not debug: the catch-all is for robustness (a broken mood
            # read must not fail a get), but swallowing it silently is how this
            # class of bug hides. If `current_mood()` ever changes shape,
            # `presentation_from_mood` raises KeyError and her face would quietly
            # fall back to "neutral" forever -- the exact defect P-317 fixed. A
            # warning puts that in the log instead of leaving a still face to
            # explain itself.
            logger.warning("mood-driven presentation skipped", exc_info=True)
    if state is not ctx.presentation:
        ctx.presentation = state
    return make_presentation_state(state.to_payload())

HANDLERS = {
    CommandType.PRESENTATION_SET: presentation_set,
    CommandType.PRESENTATION_RESET: presentation_reset,
    CommandType.PRESENTATION_GET: presentation_get,
}
