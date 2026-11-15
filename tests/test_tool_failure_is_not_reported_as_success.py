"""规格 §6：副作用不确定时记未知；失败与未知都不许当成成功写进记忆。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.capability.tools import ToolRuntime, ToolSpec, build_default_registry
from sora.cognition.commit import CognitiveCommitter
from sora.cognition.store import CognitionStore
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


class _StubModel:
    profile_id = "openai-compatible-default"
    supports_tools = True

    def __init__(self, rounds: list[list[ModelChunk]]) -> None:
        self._rounds = list(rounds)
        self.calls: list[dict[str, Any]] = []

    async def stream(
        self, *, system: str, history: list[dict[str, Any]], user_text: str, tools=None
    ):
        self.calls.append({"system": system, "history": list(history)})
        for chunk in self._rounds.pop(0):
            yield chunk


def test_the_panel_says_tool_states_in_words() -> None:
    """壳侧别把 state 原码印出来：unknown 既不是成功也不是失败。"""

    from pathlib import Path as _Path

    panel = (
        _Path(__file__).resolve().parents[1]
        / "shell"
        / "src"
        / "components"
        / "SettingsPanel.vue"
    ).read_text(encoding="utf-8")
    assert "function toolStateLabel(" in panel
    for word in ("成功", "失败", "结果未知"):
        assert word in panel
    assert '{{ lastToolResult.state ?? "unknown" }}' not in panel


async def _assert_no_success_memory(engine) -> None:
    """失败与未知都不许在认知记忆里留下一条 tool_result 证据。"""

    from sqlalchemy import text as _text

    async with engine.connect() as conn:
        count = (
            await conn.execute(
                _text("SELECT COUNT(*) FROM evidence_events WHERE kind = 'tool_result'")
            )
        ).scalar_one()
    assert count == 0


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "tool-states.db")
    await apply_migrations(engine)
    events: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        events.append((type_, payload))

    store = ConversationStore(engine)
    await store.ensure_schema()
    yield engine, store, CognitionStore(engine), events, emit, CognitiveCommitter(engine)
    await dispose_engine(engine)


async def test_a_failed_tool_is_not_written_into_memory_as_a_success(rig, tmp_path: Path) -> None:
    engine, store, cog, events, emit, committer = rig

    async def boom(args: dict, **runtime: Any) -> Any:
        raise RuntimeError("磁盘满了")

    reg = build_default_registry()
    reg.register(
        ToolSpec(
            name="boom_write",
            toolset="custom",
            risk="low",
            requires_approval=False,
            description="测试用必失败工具",
            parameters={"type": "object", "properties": {}},
            handler=boom,
        )
    )
    tools = ToolRuntime(store, emit, data_dir=tmp_path, registry=reg)
    model = _StubModel(
        [
            [ModelChunk(text="", tool_call={"id": "c1", "name": "boom_write", "arguments": {}})],
            [ModelChunk(text="这个没做成。", done=True)],
        ]
    )
    runs = RunController(
        store, model, emit=emit, tools=tools, cognition=cog, committer=committer
    )
    started = await runs.send(conversation_id=None, text="写一下")
    await runs._active[started["run_id"]].task

    tool_messages = [h for h in model.calls[1]["history"] if h.get("role") == "tool"]
    assert tool_messages, "失败的调用也要回给模型一条工具消息"
    wire = json.loads(tool_messages[0]["content"])
    assert wire["state"] == "failed"
    assert "磁盘满了" in str(wire.get("error"))

    await _assert_no_success_memory(engine)


async def test_a_timed_out_tool_is_recorded_as_unknown(rig, tmp_path: Path) -> None:
    engine, store, cog, events, emit, _committer = rig

    async def slow(args: dict, **runtime: Any) -> Any:
        await asyncio.sleep(0.2)
        return {"ok": True}

    reg = build_default_registry()
    reg.register(
        ToolSpec(
            name="slow_write",
            toolset="custom",
            risk="low",
            requires_approval=False,
            description="测试用慢工具",
            parameters={"type": "object", "properties": {}},
            handler=slow,
        )
    )
    tools = ToolRuntime(store, emit, data_dir=tmp_path, registry=reg, timeout_s=0.02)
    result = await tools.propose(name="slow_write", args={}, idempotency_key="slow-1")
    assert result["state"] == "unknown"

    states = [payload.get("state") for type_, payload in events if type_ == "tool.result"]
    assert "unknown" in states
    assert "failed" not in states
    await _assert_no_success_memory(engine)
