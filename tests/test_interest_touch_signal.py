"""兴趣被触碰的附带信号写不进去时要留下痕迹，但这次触碰仍然算数。"""

from __future__ import annotations

import logging
from types import SimpleNamespace

from sora.ipc.handlers.life import life_interest_touch
from sora.protocol import CommandType, Envelope


class _Life:
    async def touch_interest(self, *, label: str) -> bool:
        return True


class _Needs:
    async def apply_event(self, *, deltas, source, now_iso):  # noqa: ANN001, ANN201
        raise RuntimeError("needs store unreadable")


async def test_a_broken_need_signal_keeps_the_touch_and_logs_the_failure(caplog) -> None:
    ctx = SimpleNamespace(companion_life=_Life(), needs=_Needs())
    with caplog.at_level(logging.WARNING):
        reply = await life_interest_touch(
            ctx,
            Envelope(type=CommandType.LIFE_INTEREST_TOUCH, payload={"label": "猫"}),
        )
    assert reply.type == "life.state"
    assert reply.payload["touched"] is True, "增量失败不该否掉这次触碰"
    assert "needs 增量没有写进去" in caplog.text, "写丢了却没有任何痕迹"
