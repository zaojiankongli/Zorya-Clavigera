"""提示词来源各自的读失败要留警告：外层的日志接不住被内层吞掉的异常。"""

from __future__ import annotations

import logging

from sora.runtime import contributors


class _BrokenLifeDay:
    async def today(self, limit: int = 4):
        raise RuntimeError("life day store offline")


class _BrokenEnergy:
    async def load_view(self):
        raise RuntimeError("energy store offline")


async def test_a_broken_contributor_read_is_logged(caplog) -> None:
    """读坏了仍然不贡献那一行，但日志里看得到是哪一层失败。"""

    with caplog.at_level(logging.WARNING):
        today = await contributors.life_today(_BrokenLifeDay(), "早")
        load = await contributors.energy_load(_BrokenEnergy(), "早")

    assert today is None and load is None
    assert caplog.text.count("prompt contributor read failed") == 2
