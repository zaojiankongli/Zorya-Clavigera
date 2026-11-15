"""用户点的「现在写日记」失败要留警告：那不是后台一次没写成。"""

from __future__ import annotations

import logging
from types import SimpleNamespace

from sora.ipc.handlers.diary import diary_write


class _BrokenWriter:
    async def maybe_write(self):
        raise RuntimeError("model gateway offline")


async def test_a_requested_page_that_fails_is_logged(caplog) -> None:
    """返回可读的 diary_error，同时日志里留下这次失败。"""

    ctx = SimpleNamespace(diary_writer=_BrokenWriter())
    with caplog.at_level(logging.WARNING):
        reply = await diary_write(ctx, SimpleNamespace(payload={}))

    assert str(reply.type) == "error"
    assert reply.payload["code"] == "diary_error"
    assert "diary: requested page write failed" in caplog.text
