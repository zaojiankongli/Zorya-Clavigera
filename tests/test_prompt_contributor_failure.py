"""一个上下文来源失败时要点名：安静的缺席与「本来就没有」必须分得开。"""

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


async def _noop_emit(_type: str, _payload: dict) -> None:
    return None


async def test_a_failing_contributor_is_named_and_dropped(caplog) -> None:
    """失败的行不进提示词（一次失败不该拖垮整个回合），但日志里要看得出是谁。"""

    runs = RunController(_NullStore(), _SilentModel(), emit=_noop_emit)
    spec_id = "persona.self_life"

    async def boom(_text: str) -> str:
        raise RuntimeError("contributor broke")

    runs._prompt_handlers[spec_id] = boom
    with caplog.at_level(logging.WARNING):
        items = await runs._collect_prompt_context_items("早")

    assert all(item.item_id != spec_id for item in items)
    assert f"prompt contributor {spec_id} failed" in caplog.text
