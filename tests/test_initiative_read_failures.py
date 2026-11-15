"""候选来源读坏时留一条警告：「她今天没什么可说」与「读不到」必须分得开。"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sora.application.initiative_speaker import InitiativeSpeaker


class _BrokenEnergy:
    async def load_view(self, *, now):
        raise RuntimeError("energy store offline")


async def test_a_broken_energy_read_is_logged(caplog) -> None:
    """读坏了仍然没有候选，但日志里要看得出是读坏了。"""

    speaker = InitiativeSpeaker(object(), object(), object(), energy=_BrokenEnergy())
    with caplog.at_level(logging.WARNING):
        candidate = await speaker._energy_candidate(datetime.now(UTC))

    assert candidate is None
    assert "speaker: energy read failed" in caplog.text
