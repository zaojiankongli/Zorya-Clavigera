from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from sora.presence.group_chatter import (
    SILENCE_REASONS,
    SPEAK_REASONS,
    GroupChatter,
)


class _Clock:
    def __init__(self) -> None:
        self._now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)


def _chatter(level: str = "normal") -> tuple[GroupChatter, _Clock]:
    clock = _Clock()
    return GroupChatter(clock=clock, level=level), clock


def test_a_strong_signal_can_speak_before_the_message_threshold() -> None:
    chatter, _ = _chatter()
    assert chatter.should_speak(room="9", text="有人在吗？") == (True, "spoke")


def test_a_plain_line_waits_for_enough_group_messages() -> None:
    chatter, clock = _chatter()
    reasons: list[str] = []
    for _ in range(30):
        _, reason = chatter.should_speak(room="9", text="今天天气不错")
        reasons.append(reason)
        clock.advance(25.0)
    assert "skipped_threshold" in reasons
    assert "spoke" in reasons
    assert chatter.counters["spoke"] >= 1


def test_cooldown_blocks_a_second_line_right_after_speaking() -> None:
    chatter, clock = _chatter()
    assert chatter.should_speak(room="9", text="在吗？")[0] is True
    clock.advance(1.0)
    assert chatter.should_speak(room="9", text="在吗？") == (False, "skipped_cooldown")


def test_density_cap_blocks_a_bursty_group() -> None:
    chatter, clock = _chatter()
    spoken = 0
    for _ in range(5):
        if chatter.should_speak(room="9", text="在吗？")[0]:
            spoken += 1
        clock.advance(30.0)
    assert spoken == 4
    assert chatter.counters["skipped_density"] == 1


def test_the_quiet_level_needs_two_signals_to_break_through() -> None:
    chatter, _ = _chatter("quiet")
    assert chatter.should_speak(room="9", text="在吗？") == (
        False,
        "skipped_threshold",
    )


def test_rooms_are_bounded() -> None:
    chatter, clock = _chatter()
    for index in range(GroupChatter.MAX_ROOMS + 10):
        chatter.should_speak(room=str(index), text="今天天气不错")
        clock.advance(1.0)
    assert chatter.stats()["rooms"] <= GroupChatter.MAX_ROOMS


def test_unknown_reasons_are_rejected() -> None:
    chatter, _ = _chatter()
    with pytest.raises(ValueError):
        chatter._out(True, "not-a-reason")


def test_stats_carry_counts_but_not_room_keys() -> None:
    chatter, _ = _chatter()
    chatter.should_speak(room="secret-room-123", text="在吗？")
    assert "secret-room-123" not in str(chatter.stats())
    assert set(SPEAK_REASONS) | set(SILENCE_REASONS) <= set(chatter.counters)
