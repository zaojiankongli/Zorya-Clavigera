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
            from sora.presence.mood_vocab import mood_if_current

            mood = mood_if_current(await ctx.emotion.current_mood())
            # P-337: a stale mood is not "now" -- `mood_vocab` owns that rule
            # (MOOD_FRESH_MINUTES, "mood_state has no decay path") and the prompt
            # contributor already honours it. The face did NOT, so after a long
            # absence the prompt stayed correctly silent while the avatar kept
            # smiling a feeling from days ago: one fact, two surfaces, one of them
            # wrong. Measured 2026-10-28: a row aged past 12 h still answered "happy".
            #
            # The else branch is not redundant with "skip the derivation": the whole
            # state is written back below, so a face derived while the mood was fresh
            # would otherwise be worn forever. Passing "neutral" through the same pure
            # function lets the face let go (and keeps one code path).
            #
            # P-338: `mood_if_current` already answered "does the row count as now",
            # so this branch is about the mood, not about the clock.
            if mood is not None:
                state = state.driven_by_mood(presentation_from_mood(mood))
            else:
                state = state.driven_by_mood("neutral")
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
