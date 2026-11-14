"""开口冷却的多档节奏：按 (日子, 触发, 当天第几句) 确定地抖一档。

固定 45 分钟会让她的开口像节拍器。抖动必须是**确定的**：同一天内反复评估
得到同一个门，否则「刚才还能说、下一拍又说不了」会让主动性名单自己打摆子。
"""

from __future__ import annotations

from pathlib import Path

from sora.persona.initiatives import (
    COOLDOWN_JITTER_HIGH,
    COOLDOWN_JITTER_LOW,
    COOLDOWN_MIN_DEFAULT,
    jittered_cooldown,
)

SPEAKER = (
    Path(__file__).resolve().parents[1]
    / "core"
    / "src"
    / "sora"
    / "application"
    / "initiative_speaker.py"
)


def test_the_same_inputs_always_give_the_same_cooldown() -> None:
    first = jittered_cooldown(day="2026-11-03", trigger="clock.late", used_today=0)
    for _ in range(5):
        assert jittered_cooldown(day="2026-11-03", trigger="clock.late", used_today=0) == first


def test_every_value_stays_inside_the_declared_band() -> None:
    low = round(COOLDOWN_MIN_DEFAULT * COOLDOWN_JITTER_LOW)
    high = round(COOLDOWN_MIN_DEFAULT * COOLDOWN_JITTER_HIGH)
    values = {
        jittered_cooldown(day=f"2026-{month:02d}-{day:02d}", trigger=trigger, used_today=used)
        for month in range(1, 13)
        for day in range(1, 29)
        for trigger in ("clock.late", "idle.long", "memory.pending_commitment")
        for used in range(5)
    }
    assert values, "样本不能为空"
    assert min(values) >= low, f"最短的一档 {min(values)} 分钟短于 {low}"
    assert max(values) <= high, f"最长的一档 {max(values)} 分钟长于 {high}"


def test_the_rhythm_is_not_a_metronome() -> None:
    """样本里必须出现多个不同的档位，否则这个函数等于没接。"""

    values = {
        jittered_cooldown(day=f"2026-11-{day:02d}", trigger="idle.long", used_today=0)
        for day in range(1, 29)
    }
    assert len(values) >= 5, f"29 天只出现 {len(values)} 档，节奏仍然过于整齐"


def test_a_larger_base_scales_the_whole_band() -> None:
    tight = jittered_cooldown(day="2026-11-03", trigger="idle.long", used_today=0, base_minutes=10)
    wide = jittered_cooldown(day="2026-11-03", trigger="idle.long", used_today=0, base_minutes=90)
    assert 7 <= tight <= 13
    assert 63 <= wide <= 117


def test_the_speaker_passes_the_jittered_window() -> None:
    """两处开口入口都必须把抖动值传进 explain_pick，否则只是一段死代码。"""

    source = SPEAKER.read_text(encoding="utf-8")
    assert source.count("cooldown_minutes=jittered_cooldown(") == 2, (
        "两个入口（单触发与候选路径）都要用抖动冷却"
    )
