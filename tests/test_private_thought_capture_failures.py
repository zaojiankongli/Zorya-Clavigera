# 她那句私密想法没记下来时必须留警告：内容丢失不能只在默认级别以下出现。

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


class _Inner:
    async def private_space_enabled(self) -> bool:
        return True

    def capture_private_thought(self, text: str) -> str:
        return "我先记一下"

    async def add_thought(self, *, content: str, kind: str) -> None:
        raise RuntimeError("inner store offline")


async def test_a_lost_private_thought_is_a_warning(caplog) -> None:
    """私密想法写不进去仍然不失败回合，但日志里要看得到这次损失。"""

    runs = RunController(_NullStore(), _SilentModel(), emit=None)
    runs._inner = _Inner()

    with caplog.at_level(logging.WARNING):
        await runs._capture_her_private_thought("我先记一下，这件事挺重要")

    assert "private thought capture skipped" in caplog.text
