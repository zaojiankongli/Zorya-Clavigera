from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from typing import Any

#: 语义表情词表。这是 Core 说的话，渲染层负责翻译成具体模型参数；词表比任何
#: 一个渲染器支持的项更多，缺项由渲染层退到中性，不允许静默变成空值。
EMOTIONS = frozenset(
    {
        "neutral",
        "happy",
        "sad",
        "surprised",
        "thinking",
        "listening",
        # R6：直播里最常出现、旧词表说不出来的四种状态。
        "excited",
        "amused",
        "confused",
        "embarrassed",
    }
)
EXPRESSIONS = frozenset(
    {"neutral", "smile", "blink", "frown", "wide_eyes", "laugh", "pout", "blush"}
)
MOTIONS = frozenset({"idle", "nod", "shake", "wave", "tilt", "shrug"})


def _number(value: Any, name: str) -> float:
    """把一个载荷值变成数字，或用 ValueError 说清楚哪里不对。

    调用方（presentation.set）只捕 ValueError；让 TypeError/AttributeError 冒出去
    会变成未处理错误，而不是一条 presentation_error。
    """

    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"{name} must be a number")
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number") from exc


def _object(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object")
    return value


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
            g = _object(patch["gaze"], "gaze")
            gaze["x"] = _number(g.get("x", gaze["x"]), "gaze.x")
            gaze["y"] = _number(g.get("y", gaze["y"]), "gaze.y")
            gaze["x"] = max(-1.0, min(1.0, gaze["x"]))
            gaze["y"] = max(-1.0, min(1.0, gaze["y"]))
        lip = dict(self.lip_sync)
        if "lip_sync" in patch and patch["lip_sync"] is not None:
            ls = _object(patch["lip_sync"], "lip_sync")
            lip["active"] = bool(ls.get("active", lip["active"]))
            level = _number(ls.get("level", lip["level"]), "lip_sync.level")
            lip["level"] = max(0.0, min(1.0, level))
        listen = dict(self.listen)
        if "listen" in patch and patch["listen"] is not None:
            ls_state = _object(patch["listen"], "listen")
            listen["active"] = bool(ls_state.get("active", listen["active"]))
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
