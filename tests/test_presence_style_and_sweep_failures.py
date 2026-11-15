# 四处失败原来只到 debug：草稿丢失、整次清扫跳过、语音风格失去情绪与关系。

from __future__ import annotations

import logging

from sora.presence.curiosity_sweep import CuriositySweepRunner
from sora.presence.voice_style import tts_style_line


class _BrokenProducer:
    async def sweep(self):
        raise RuntimeError("curiosity store offline")


class _BrokenEmotion:
    async def current_mood(self):
        raise RuntimeError("emotion store offline")


class _BrokenRelationship:
    async def relationship(self):
        raise RuntimeError("relationship store offline")


async def test_a_skipped_sweep_is_a_warning(caplog) -> None:
    """清扫失败仍然返回 0 且不重试，但要能在日志里看到跳过一次。"""

    runner = CuriositySweepRunner(_BrokenProducer())
    with caplog.at_level(logging.WARNING):
        added = await runner.maybe_sweep()

    assert added == 0
    assert "curiosity sweep skipped" in caplog.text


async def test_a_style_line_without_mood_or_relationship_is_logged(caplog) -> None:
    """两处读失败时这条风格行整个不出现（照旧返回 None），但两处都要留警告。"""

    with caplog.at_level(logging.WARNING):
        line = await tts_style_line(_BrokenEmotion(), _BrokenRelationship())

    assert line is None
    assert caplog.text.count("voice style:") == 2
