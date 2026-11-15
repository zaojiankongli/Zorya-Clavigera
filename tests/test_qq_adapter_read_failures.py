# 回执记录的读与写失败原来只到 debug：重启后多发一次气泡就查不到原因。

from __future__ import annotations

import logging
from types import SimpleNamespace

from sora.gateway.adapters.qq_bot import QqBotAdapter


class _BrokenStore:
    async def reply_was_sent(self, route: str, message_id: str) -> bool:
        raise RuntimeError("gateway store offline")

    async def mark_reply_sent(self, route: str, message_id: str) -> None:
        raise RuntimeError("gateway store offline")


def _adapter() -> QqBotAdapter:
    return QqBotAdapter(
        SimpleNamespace(store=_BrokenStore()),
        SimpleNamespace(enabled=False, error=None, app_id="app-1"),
    )


def _message():
    return SimpleNamespace(
        channel="qq", sender_id="user-1", conversation_key="conv-1", message_id="msg-1"
    )


async def test_a_failed_sent_check_is_a_warning(caplog) -> None:
    """查不到就按「没发过」处理，但要能在日志里看到查失败。"""

    with caplog.at_level(logging.WARNING):
        sent = await _adapter()._was_sent(_message())

    assert sent is False
    assert "could not check the send record" in caplog.text


async def test_a_failed_sent_record_is_a_warning(caplog) -> None:
    """写不进发送记录只留在内存里，但要能在日志里看到没写上。"""

    with caplog.at_level(logging.WARNING):
        await _adapter()._record_sent(_message())

    assert "could not record the send" in caplog.text
