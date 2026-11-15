"""diag.state 的每一段读失败也要留一条警告：null 与「本来就是空」在进程外必须分得开。"""

from __future__ import annotations

import logging
from types import SimpleNamespace

from sora.ipc.handlers.system import diag_get


class _BrokenBoard:
    def snapshot(self):
        raise RuntimeError("health board offline")


async def _db_ok() -> bool:
    return True


def _ctx(**overrides):
    values = dict(
        db_ok=_db_ok,
        providers={},
        model_profile="offline-v1",
        voice_profile="disabled",
        sqlite_vec="disabled",
        data_dir="C:/tmp/data",
        uptime_ms=1234,
        clock_watch=None,
        presence=None,
        turn_diagnostics=None,
        content_packs=None,
        persona_selection=None,
        health=_BrokenBoard(),
    )
    values.update(overrides)
    return SimpleNamespace(**values)


async def test_a_failed_diag_read_is_logged(caplog) -> None:
    """读坏了仍是 null（诊断页不该因为一段读坏而整页失败），但日志里要看得出是哪一段。"""

    with caplog.at_level(logging.WARNING):
        reply = await diag_get(_ctx(), SimpleNamespace(payload={}))

    assert reply.payload["health"] is None
    assert "health board read failed" in caplog.text
    assert reply.payload["db_ok"] is True
    assert reply.payload["uptime_ms"] == 1234
