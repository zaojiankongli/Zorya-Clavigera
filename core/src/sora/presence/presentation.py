from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from typing import Any

from pydantic import BaseModel

EMOTIONS = frozenset({"neutral", "happy", "sad", "surprised", "thinking", "listening"})
EXPRESSIONS = frozenset({"neutral", "smile", "blink", "frown", "wide_eyes"})
MOTIONS = frozenset({"idle", "nod", "shake", "wave"})


class Gaze(BaseModel):
    x: float = 0.0
    y: float = 0.0


class LipSync(BaseModel):
    active: bool = False
    level: float = 0.0


class ListenState(BaseModel):
    active: bool = False


@dataclass(slots=True)
class PresentationState:
    emotion: str = "neutral"
    expression: str = "neutral"
    motion: str = "idle"
    gaze: dict[str, float] = field(default_factory=lambda: {"x": 0.0, "y": 0.0})
    lip_sync: dict[str, Any] = field(default_factory=lambda: {"active": False, "level": 0.0})
    listen: dict[str, Any] = field(default_factory=lambda: {"active": False})
    renderer: str = "stub"

    def to_payload(self) -> dict[str, Any]:
        return asdict(self)

    def apply_patch(self, patch: dict[str, Any]) -> PresentationState:
        emotion = patch.get("emotion", self.emotion)
        expression = patch.get("expression", self.expression)
        motion = patch.get("motion", self.motion)
        if emotion not in EMOTIONS:
            raise ValueError(f"unknown emotion {emotion}")
        if expression not in EXPRESSIONS:
            raise ValueError(f"unknown expression {expression}")
        if motion not in MOTIONS:
            raise ValueError(f"unknown motion {motion}")
        gaze = dict(self.gaze)
        if "gaze" in patch and patch["gaze"] is not None:
            g = patch["gaze"]
            gaze["x"] = float(g.get("x", gaze["x"]))
            gaze["y"] = float(g.get("y", gaze["y"]))
            gaze["x"] = max(-1.0, min(1.0, gaze["x"]))
            gaze["y"] = max(-1.0, min(1.0, gaze["y"]))
        lip = dict(self.lip_sync)
        if "lip_sync" in patch and patch["lip_sync"] is not None:
            ls = patch["lip_sync"]
            lip["active"] = bool(ls.get("active", lip["active"]))
            level = float(ls.get("level", lip["level"]))
            lip["level"] = max(0.0, min(1.0, level))
        listen = dict(self.listen)
        if "listen" in patch and patch["listen"] is not None:
            listen["active"] = bool(patch["listen"].get("active", listen["active"]))
        return replace(
            self,
            emotion=emotion,
            expression=expression,
            motion=motion,
            gaze=gaze,
            lip_sync=lip,
            listen=listen,
        )


    def driven_by_mood(self, emotion: str | None) -> PresentationState:
        """This state with a mood-derived emotion applied (P-317).

        Measured 2026-10-28: nothing in production ever changed her face. The
        shell calls `presentation.reset`/`presentation.get` but never
        `presentation.set`, and the only writer of ``ctx.presentation`` is its
        initialization -- so ``emotion`` stayed "neutral" for the whole life of
        the app while Core computed a real mood every turn.

        `presentation_from_mood` already existed and says what it is for
        ("limited mapping to semantic presentation emotion, **not a replacement
        for user set**"). This is the missing application of it: the caller owns
        the "did the user pin it" question (see the pinned flag in the IPC
        layer), and this only knows how to apply an emotion safely.

        Returns ``self`` unchanged when the mood says nothing, names an emotion
        the renderer does not know, or agrees with what is already showing --
        so a caller can compare identity to decide whether to push an update.
        """
        if emotion is None or emotion not in EMOTIONS or emotion == self.emotion:
            return self
        return replace(self, emotion=emotion)

def default_presentation(*, renderer: str = "stub") -> PresentationState:
    return PresentationState(renderer=renderer)
