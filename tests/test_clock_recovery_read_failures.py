"""时钟变更恢复的每一步读失败都要留警告：报「没有要移动的」与「修复失败了」是两件事。"""

from __future__ import annotations

import logging

from sora.application.clock_recovery import ClockRecovery


class _BrokenLifeDay:
    async def recompute_days(self) -> int:
        raise RuntimeError("life day store offline")


async def test_a_failed_calendar_recompute_is_logged(caplog) -> None:
    """重算失败时报告仍是 0（启动不能因此停下），但日志里要看得出是失败。"""

    recovery = ClockRecovery(watch=object(), life_day=_BrokenLifeDay())
    with caplog.at_level(logging.WARNING):
        moved = await recovery._recompute_calendar()

    assert moved == 0
    assert "clock recovery: calendar recompute failed" in caplog.text
