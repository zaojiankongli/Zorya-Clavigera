# 记忆写入失败时只发了一条没人订阅的 memory.updated，日志里什么都没有。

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


class _BrokenCommitter:
    async def commit_many(self, *, changes: Any) -> int:
        raise RuntimeError("committer offline")


async def test_a_failed_memory_commit_is_logged(caplog) -> None:
    """仍然按「不可用」处理、回合照常，但日志里要看得出这次提交失败了。"""

    emitted: list[tuple[str, dict]] = []

    async def emit(kind: str, payload: dict) -> None:
        emitted.append((kind, payload))

    runs = RunController(_NullStore(), _SilentModel(), emit=emit)
    runs._committer = _BrokenCommitter()

    with caplog.at_level(logging.WARNING):
        holder = await runs._commit_user_turn(
            conversation_id="conv-1",
            run_id=None,
            content="我今天有点累",
            message_id="m-1",
        )

    assert holder == {}
    assert ("memory.updated", {"conversation_id": "conv-1", "status": "unavailable"}) in emitted
    assert "memory: user-turn commit failed" in caplog.text
