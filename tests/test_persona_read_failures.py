# 内在空间的广播与关怀提议的信号反馈原来只到 debug：默认级别下等于没有。

from __future__ import annotations

import logging
from types import SimpleNamespace

from sora.ipc.handlers.autonomy import _care_offer_feedback
from sora.ipc.handlers.inner import inner_forget


class _BrokenNeeds:
    async def apply_event(self, **kwargs):
        raise RuntimeError("needs store offline")


class _Inner:
    async def forget_private_item(self, thought_id: str) -> bool:
        return True

    async def list_private(self):
        return []

    async def list_shared(self):
        return []

    async def private_space_enabled(self) -> bool:
        return True


async def test_a_failed_care_offer_signal_is_a_warning(caplog) -> None:
    """信号写失败仍然不否掉已记录的决定，但要能在日志里看到。"""

    ctx = SimpleNamespace(needs=_BrokenNeeds())
    with caplog.at_level(logging.WARNING):
        await _care_offer_feedback(ctx, kind="care_offer", candidate_id="c1", accept=True)

    assert "care offer needs feedback skipped" in caplog.text


async def test_a_failed_inner_broadcast_is_a_warning(caplog) -> None:
    """广播失败仍然不让删除失败，但要能在日志里看到别的窗口没收到。"""

    async def boom(_kind: str, _payload: dict) -> None:
        raise RuntimeError("window emitter offline")

    ctx = SimpleNamespace(inner=_Inner(), emit=boom)
    envelope = SimpleNamespace(payload={"thought_id": "t1"})
    with caplog.at_level(logging.WARNING):
        reply = await inner_forget(ctx, envelope)

    assert "inner.state broadcast skipped" in caplog.text
    assert reply.payload["forgotten"] is True
