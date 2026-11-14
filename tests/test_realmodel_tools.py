from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.capability.tools import ToolRuntime, openai_tool_defs
from sora.ports.model import ModelChunk, OpenAICompatibleModel
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    cs = ConversationStore(engine)
    await cs.ensure_schema()
    yield cs
    await dispose_engine(engine)


@pytest.fixture
def events():
    out: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        out.append((type_, payload))

    return out, emit


class _StubModel:
    """Scripted model: yields queued chunks per stream() call."""

    profile_id = "openai-compatible-default"
    supports_tools = True

    def __init__(self, rounds: list[list[ModelChunk]]) -> None:
        self._rounds = list(rounds)
        self.calls: list[dict[str, Any]] = []

    async def stream(
        self,
        *,
        system: str,
        history: list[dict[str, Any]],
        user_text: str,
        tools: list[dict[str, Any]] | None = None,
    ):
        self.calls.append(
            {"system": system, "history": list(history), "user_text": user_text, "tools": tools}
        )
        for c in self._rounds.pop(0):
            yield c


async def test_auto_tool_loop_executes_and_continues(store, events, tmp_path: Path) -> None:
    """Model calls notify (auto) → result fed back → model finishes (real loop)."""
    out, emit = events
    tools = ToolRuntime(store, emit, data_dir=tmp_path)
    model = _StubModel(
        [
            [
                ModelChunk(
                    text="",
                    tool_call={
                        "id": "call_1",
                        "name": "notify",
                        "arguments": {"title": "提醒", "body": "该喝水了"},
                    },
                ),
            ],
            [ModelChunk(text="已设置提醒。", done=True)],
        ]
    )
    runs = RunController(store, model, emit=emit, tools=tools)
    started = await runs.send(conversation_id=None, text="提醒我喝水")
    task = runs._active[started["run_id"]].task
    await task

    assert model.calls[0]["tools"] is not None
    # the current user turn is carried by user_text only — never duplicated
    # via history (review 2026-09-19 regression test)
    user_turns = [
        h
        for h in model.calls[0]["history"]
        if h.get("role") == "user" and h.get("content") == "提醒我喝水"
    ]
    assert user_turns == []
    # continuation call carried the tool exchange
    assert any(h.get("role") == "tool" for h in model.calls[1]["history"])
    assert model.calls[1]["user_text"] == ""
    assert [h["content"] for h in model.calls[1]["history"] if h["role"] == "user"] == [
        "提醒我喝水"
    ]
    assert [h["role"] for h in model.calls[1]["history"]] == ["user", "assistant", "tool"]
    assert "该喝水了" in json.dumps(model.calls[1]["history"], ensure_ascii=False)
    # auto tool actually executed
    log = tmp_path / "notifications.log"
    assert log.exists() and "该喝水了" in log.read_text(encoding="utf-8")
    # final text completed, run complete
    types = [t for t, _ in out]
    assert "tool.result" in types
    assert out[-1][0] == "conversation.message"
    assert out[-1][1]["status"] == "complete"


async def test_tool_result_is_remembered_next_turn(store, events, tmp_path: Path) -> None:
    """Executed tool results become evidence the next turn's system prompt sees."""
    out, emit = events
    tools = ToolRuntime(store, emit, data_dir=tmp_path)
    model = _StubModel(
        [
            [
                ModelChunk(
                    text="",
                    tool_call={
                        "id": "call_1",
                        "name": "notify",
                        "arguments": {"title": "提醒", "body": "该喝水了"},
                    },
                ),
            ],
            [ModelChunk(text="已设置提醒。", done=True)],
            [ModelChunk(text="记录在案。", done=True)],
        ]
    )
    runs = RunController(store, model, emit=emit, tools=tools)
    started = await runs.send(conversation_id=None, text="提醒我喝水")
    await runs._active[started["run_id"]].task

    evidence = await store.recent_tool_evidence()
    assert evidence and evidence[0]["kind"] == "tool_result"
    assert "该喝水了" in evidence[0]["content"]

    started2 = await runs.send(conversation_id=started["conversation_id"], text="刚才提醒设置了吗")
    await runs._active[started2["run_id"]].task
    assert "近期工具记录" in model.calls[-1]["system"]
    assert "该喝水了" in model.calls[-1]["system"]


async def test_risky_tool_stops_turn_without_fake_success(store, events, tmp_path: Path) -> None:
    """open_link needs approval: turn ends honestly, nothing executed."""
    out, emit = events
    tools = ToolRuntime(store, emit, data_dir=tmp_path)
    model = _StubModel(
        [
            [
                ModelChunk(
                    text="帮你打开链接。",
                    tool_call={
                        "id": "call_9",
                        "name": "open_link",
                        "arguments": {"url": "https://example.com"},
                    },
                ),
            ],
        ]
    )
    runs = RunController(store, model, emit=emit, tools=tools)
    started = await runs.send(conversation_id=None, text="打开 example.com")
    task = runs._active[started["run_id"]].task
    await task

    approvals = [p for t, p in out if t == "tool.approval_required"]
    assert len(approvals) == 1
    assert approvals[0]["name"] == "open_link"
    # no tool.result: nothing was executed
    assert not [t for t, _ in out if t == "tool.result"]
    # assistant turn completed with the honest note
    final = out[-1][1]
    assert final["status"] == "complete"
    assert "不会假设它已执行" in final["content"]
    # model was NOT called a second time (no continuation before approval)
    assert len(model.calls) == 1


def test_openai_tool_defs_format() -> None:
    defs = openai_tool_defs()
    names = {d["function"]["name"] for d in defs}
    assert names == {
        "notify",
        "open_link",
        "save_note",
        "memory_expand",
        "skill_view",
        "skill_write",
    }
    for d in defs:
        assert d["type"] == "function"
        assert d["function"]["parameters"]["type"] == "object"


def _sse(lines: list[str]) -> httpx.Response:
    body = "".join(f"data: {line}\n\n" for line in lines) + "data: [DONE]\n\n"
    return httpx.Response(
        200,
        content=body.encode("utf-8"),
        headers={"content-type": "text/event-stream"},
    )


async def test_openai_adapter_tool_call_parsing() -> None:
    """Fragments across deltas assemble into one tool_call chunk; tool history passthrough."""
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content.decode("utf-8"))
        return _sse(
            [
                json.dumps({"choices": [{"delta": {"content": "让我记一下"}}]}),
                json.dumps(
                    {
                        "choices": [
                            {
                                "delta": {
                                    "tool_calls": [
                                        {
                                            "index": 0,
                                            "id": "callA",
                                            "function": {"name": "save_note"},
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                ),
                json.dumps(
                    {
                        "choices": [
                            {
                                "delta": {
                                    "tool_calls": [
                                        {"index": 0, "function": {"arguments": '{"text":'}}
                                    ]
                                }
                            }
                        ]
                    }
                ),
                json.dumps(
                    {
                        "choices": [
                            {
                                "delta": {
                                    "tool_calls": [
                                        {"index": 0, "function": {"arguments": ' "hi"}'}}
                                    ]
                                }
                            }
                        ]
                    }
                ),
            ]
        )

    model = OpenAICompatibleModel(
        {"api_key": "k", "base_url": "https://gw.test/v1", "model": "m"},
        transport=httpx.MockTransport(handler),
    )
    chunks: list[ModelChunk] = []
    async for c in model.stream(
        system="s",
        history=[
            {"role": "user", "content": "hi"},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "c0",
                        "type": "function",
                        "function": {"name": "notify", "arguments": "{}"},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "c0", "content": '{"ok": true}'},
        ],
        user_text="记笔记",
        tools=openai_tool_defs(),
    ):
        chunks.append(c)

    # request carried tools + verbatim tool exchange
    p = captured["payload"]
    tool_names = [d["function"]["name"] for d in p["tools"]]
    assert "notify" in tool_names
    roles = [m["role"] for m in p["messages"]]
    assert roles == ["system", "user", "assistant", "tool", "user"]
    assert p["messages"][2]["tool_calls"][0]["function"]["name"] == "notify"
    assert p["messages"][3]["tool_call_id"] == "c0"
    # assembled tool_call chunk
    calls = [c.tool_call for c in chunks if c.tool_call]
    assert len(calls) == 1
    assert calls[0]["name"] == "save_note"
    assert calls[0]["arguments"] == {"text": "hi"}
    assert chunks[-1].done is True
