"""台账与所有者写入的失败要留警告：预算读数与实际不符、她「没注意到」，都可能只是写失败。"""

from __future__ import annotations

import logging
from typing import Any

from sora.runtime.runs import RunController


class _NullStore:
    def __getattr__(self, name: str) -> Any:
        raise AttributeError(f"unexpected store call: {name}")


class _SilentModel:
    profile_id = "offline-v1"
    supports_tools = False

    async def stream(self, *, system, history, user_text, tools=None):
        yield type("C", (), {"text": "好。", "done": True})()


class _BrokenBudget:
    async def settle(self, *, attempt_id: str, usage: Any) -> None:
        raise RuntimeError("budget ledger offline")


class _BrokenEmotion:
    async def record_user_affect_statement(self, *, content: str, event_ref: str):
        raise RuntimeError("emotion store offline")


async def test_a_failed_budget_settle_is_logged(caplog) -> None:
    """结算失败仍然不失败回合，但日志里要看得出台账没写上。"""

    runs = RunController(_NullStore(), _SilentModel(), emit=None)
    runs._budget = _BrokenBudget()

    with caplog.at_level(logging.WARNING):
        await runs._settle_chat_request("attempt-1", None)
    assert "budget: settle failed" in caplog.text


async def test_a_failed_owner_write_is_logged(caplog) -> None:
    """所有者写入失败仍然不影响回合，但日志里要看得出是谁没写成。"""

    runs = RunController(_NullStore(), _SilentModel(), emit=None)
    runs._emotion = _BrokenEmotion()

    with caplog.at_level(logging.WARNING):
        await runs._legacy_owner_writes("今天有点累", "conv-1")
    assert "owner write failed: emotion" in caplog.text
