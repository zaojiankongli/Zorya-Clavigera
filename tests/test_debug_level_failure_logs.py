"""几处「失败不拖垮调用方」的路径原来只到 debug：警告级才追得到。"""

from __future__ import annotations

import logging
from types import SimpleNamespace

from sora.ipc.handlers.autonomy import _broadcast_goal
from sora.ipc.handlers.life import life_override_clear


async def test_a_failed_goal_broadcast_is_a_warning(caplog) -> None:
    """推送失败仍然不让命令失败，但要在日志里看得到。"""

    async def boom(_type: str, _payload: dict) -> None:
        raise RuntimeError("window emitter offline")

    ctx = SimpleNamespace(emit=boom)
    with caplog.at_level(logging.WARNING):
        await _broadcast_goal(ctx, {"goal_id": "g1"})

    assert "goal.state broadcast failed" in caplog.text


async def test_a_failed_deferred_delivery_after_clearing_is_a_warning(caplog) -> None:
    """清掉忙碌之后补发失败：命令照常回答，但要留一条警告。"""

    class _Life:
        async def clear_override(self):
            return {"override": None}

    class _Runs:
        async def flush_deferred(self):
            raise RuntimeError("deferred pump offline")

    ctx = SimpleNamespace(companion_life=_Life(), runs=_Runs())
    with caplog.at_level(logging.WARNING):
        reply = await life_override_clear(ctx, SimpleNamespace(payload={}))

    assert reply.type == "life.state"
    assert "deferred delivery after clear_override failed" in caplog.text
