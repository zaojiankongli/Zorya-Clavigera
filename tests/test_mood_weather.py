# 情绪外化三档天气（Starlit 借题）：UI 只给三档，不给数值。
#
# 档位由 Core 的 mood_vocab 唯一决定；emotion.get 的 weather 与
# suggested_presentation 共用同一个「现在」判定，陈旧行一起安静。

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import text

from sora.cognition.emotion import AppraisalEmotionStore
from sora.ipc.handlers.self_model import emotion_get
from sora.ipc.server import CoreContext
from sora.presence.mood_vocab import _MOOD_WEATHER, mood_weather
from sora.presence.presentation import EMOTIONS
from sora.protocol import Envelope
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest.mark.parametrize(
    ("presentation", "band", "label"),
    [
        ("happy", "sunny", "晴"),
        ("sad", "rainy", "雨"),
        ("surprised", "cloudy", "多云"),
        ("neutral", "cloudy", "多云"),
        ("excited", "sunny", "晴"),
        ("amused", "cloudy", "多云"),
        ("confused", "rainy", "雨"),
        ("embarrassed", "rainy", "雨"),
        ("thinking", "cloudy", "多云"),
        ("listening", "cloudy", "多云"),
    ],
)
def test_the_three_weather_bands(presentation: str, band: str, label: str) -> None:
    assert mood_weather(presentation) == {"band": band, "label": label}


def test_no_current_mood_claims_no_weather() -> None:
    assert mood_weather(None) is None
    assert mood_weather("unknown-emotion") is None


def test_every_declared_emotion_has_a_weather_band() -> None:
    """词表扩到十个后，任何语义情绪都得有天气，否则生活卡片会静默空白。"""

    assert set(EMOTIONS) == set(_MOOD_WEATHER)


async def test_emotion_get_weather_goes_quiet_with_a_stale_row(tmp_path: Path) -> None:
    engine = await create_engine(tmp_path / "weather.db")
    await apply_migrations(engine)
    try:
        emotion = AppraisalEmotionStore(engine)

        async def _healthy() -> bool:
            return True

        ctx = CoreContext(token="t", data_dir=".", health_fn=_healthy)
        ctx.emotion = emotion
        ask = Envelope(type="emotion.get", payload={})

        await emotion.update_mood(valence=0.6, arousal=0.4)
        live = (await emotion_get(ctx, ask)).payload
        assert live["suggested_presentation"] == "happy"
        assert live["weather"] == {"band": "sunny", "label": "晴"}

        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE mood_state SET updated_at = :t WHERE id = 1"),
                {"t": "2020-01-01T00:00:00+00:00"},
            )
        aged = (await emotion_get(ctx, ask)).payload
        assert aged["suggested_presentation"] is None
        assert aged["weather"] is None, "陈旧行不能声称现在的天气"
        assert aged["mood"] is not None, "存储的事实仍然可读"
    finally:
        await dispose_engine(engine)