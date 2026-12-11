from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, field

from sora.cognition.vocabulary import language_terms
from sora.ports.clock import Clock, SystemClock

#: 公开群的发言档位：用户只面对三档，内部映射到节奏参数。
GROUP_CHATTER_LEVELS: tuple[str, ...] = ("quiet", "normal", "active")

SPEAK_REASONS: frozenset[str] = frozenset({"spoke"})
SILENCE_REASONS: frozenset[str] = frozenset(
    {
        "skipped_disabled",
        "skipped_cooldown",
        "skipped_density",
        "skipped_threshold",
        "skipped_unscored",
    }
)

_QUESTION_MARKERS = ("？", "?", "吗", "呢", "怎么", "为什么", "为啥")
_HELP_MARKERS = ("帮忙", "帮个忙", "求助", "怎么办", "救命", "不会弄")
#: 情绪线索。唯一声明在 vocabulary 模块的 language resources。
_EMOTION_MARKERS = language_terms("emotion")
_CONFLICT_MARKERS = ("吵", "凭什么", "过分", "别说了", "闭嘴")


@dataclass(frozen=True, slots=True)
class ChatterProfile:
    cooldown_s: float
    density_window_s: float
    density_cap: int
    min_messages: int
    max_messages: int
    strong_min_signals: int


_PROFILES: dict[str, ChatterProfile] = {
    "quiet": ChatterProfile(60.0, 600.0, 2, 12, 24, 2),
    "normal": ChatterProfile(20.0, 300.0, 4, 6, 14, 1),
    "active": ChatterProfile(8.0, 300.0, 6, 3, 8, 1),
}


@dataclass
class _RoomState:
    last_spoke_at: float | None = None
    last_msg_at: float | None = None
    count: int = 0
    threshold: int | None = None
    spoke_times: deque[float] = field(default_factory=deque)


class GroupChatter:
    MAX_ROOMS = 256
    SILENCE_RESET_S = 300.0
    ROOM_IDLE_S = 86400.0

    def __init__(
        self,
        *,
        clock: Clock | None = None,
        level: str = "normal",
        enabled: bool = True,
    ) -> None:
        if level not in _PROFILES:
            raise ValueError(f"unknown group chatter level: {level}")
        self._clock = clock or SystemClock()
        self._level = level
        self._profile = _PROFILES[level]
        self._enabled = enabled
        self._rooms: dict[str, _RoomState] = {}
        self.counters = {
            "spoke": 0,
            "skipped_disabled": 0,
            "skipped_cooldown": 0,
            "skipped_density": 0,
            "skipped_threshold": 0,
            "skipped_unscored": 0,
            "silence_resets": 0,
            "decision_errors": 0,
        }

    def should_speak(
        self,
        *,
        room: str,
        text: str,
        has_media: bool = False,
        now: float | None = None,
    ) -> tuple[bool, str]:
        if not self._enabled:
            return self._out(False, "skipped_disabled")
        moment = self._now(now)
        self._prune(moment)
        state = self._state(room, moment)
        if (
            state.last_msg_at is not None
            and moment - state.last_msg_at > self.SILENCE_RESET_S
        ):
            state.count = 0
            self.counters["silence_resets"] += 1
        state.last_msg_at = moment
        profile = self._profile
        if (
            state.last_spoke_at is not None
            and moment - state.last_spoke_at < profile.cooldown_s
        ):
            return self._out(False, "skipped_cooldown")
        while state.spoke_times and moment - state.spoke_times[0] > profile.density_window_s:
            state.spoke_times.popleft()
        if len(state.spoke_times) >= profile.density_cap:
            return self._out(False, "skipped_density")
        score, signals = self._score(text, has_media)
        if score <= 0 and not has_media:
            return self._out(False, "skipped_unscored")
        state.count += 1
        if state.threshold is None:
            state.threshold = random.randint(
                profile.min_messages, profile.max_messages
            )
        if signals < profile.strong_min_signals and state.count < state.threshold:
            return self._out(False, "skipped_threshold")
        state.last_spoke_at = moment
        state.spoke_times.append(moment)
        state.count = 0
        state.threshold = random.randint(profile.min_messages, profile.max_messages)
        return self._out(True, "spoke")

    def stats(self) -> dict:
        return {
            "enabled": self._enabled,
            "level": self._level,
            "rooms": len(self._rooms),
            "counters": dict(self.counters),
        }

    def _now(self, now: float | None) -> float:
        if now is not None:
            return now
        return self._clock.now().timestamp()

    def _state(self, room: str, moment: float) -> _RoomState:
        state = self._rooms.get(room)
        if state is not None:
            return state
        if len(self._rooms) >= self.MAX_ROOMS:
            oldest = min(
                self._rooms,
                key=lambda key: self._rooms[key].last_msg_at or 0.0,
            )
            self._rooms.pop(oldest, None)
        state = _RoomState()
        self._rooms[room] = state
        return state

    def _prune(self, moment: float) -> None:
        stale = [
            key
            for key, state in self._rooms.items()
            if state.last_msg_at is not None
            and moment - state.last_msg_at > self.ROOM_IDLE_S
        ]
        for key in stale:
            self._rooms.pop(key, None)

    def _out(self, spoke: bool, reason: str) -> tuple[bool, str]:
        allowed = SPEAK_REASONS if spoke else SILENCE_REASONS
        if reason not in allowed:
            raise ValueError(f"unknown group chatter reason: {reason}")
        self.counters[reason] += 1
        return spoke, reason

    @staticmethod
    def _score(text: str, has_media: bool) -> tuple[int, int]:
        body = text.strip()
        signals = 0
        score = 0
        if has_media:
            signals += 1
            score += 1
        if any(marker in body for marker in _QUESTION_MARKERS):
            signals += 1
            score += 1
        if any(marker in body for marker in _HELP_MARKERS):
            signals += 1
            score += 1
        if any(marker in body for marker in _EMOTION_MARKERS):
            signals += 1
            score += 1
        if any(marker in body for marker in _CONFLICT_MARKERS):
            signals += 1
            score += 1
        if score == 0 and len(body) >= 4 and any(
            "\u4e00" <= ch <= "\u9fff" or ch.isalpha() for ch in body
        ):
            # 有内容但平淡的陈述：算弱信号，只累计、不越过阈值。
            score = 1
        return score, signals
