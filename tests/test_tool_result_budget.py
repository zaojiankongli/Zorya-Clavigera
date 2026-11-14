"""Tool-result context budget (survey §3.1 P0-2).

Tool results are fed back into the exchange as full JSON text with no bound:
a retrieval tool returning 200KB puts ~50k estimated tokens into the turn, and
the turn re-sends that exchange every subsequent model round. The survey's
borrow is AstrBot's spillover discipline -- over-budget results land somewhere
retrievable and the model gets a preview + pointer, plus a nudge when the same
tool is called repeatedly with the same arguments. Rounds stay at 3: what is
bounded here is what ONE round may carry, not how many rounds exist.
"""

from __future__ import annotations

from typing import Any

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


def _tool_call(call_id: str, args: dict[str, Any]) -> dict[str, Any]:
    return {"id": call_id, "name": "echo", "arguments": args}


class _ToolLoopModel:
    """Calls one tool per round from a script, then completes."""

    profile_id = "offline-v1"
    supports_tools = True

    def __init__(self, calls: list[dict[str, Any]]) -> None:
        self.script = list(calls)
        self.tool_messages: list[str] = []

    async def stream(self, *, system, history, user_text, tools=None, **_kw):
        for message in history:
            if message.get("role") == "tool":
                self.tool_messages.append(str(message.get("content", "")))
        call = self.script.pop(0) if self.script else None
        if call is not None:
            yield type("C", (), {"text": None, "done": False, "tool_call": call, "usage": None})()
            return
        yield type("C", (), {"text": "好。", "done": True, "usage": None})()


class _EchoToolRuntime:
    """Returns a controllable payload; records calls for the repeat nudge."""

    supports_usage_request = False

    def __init__(self, payloads: list[str] | None = None) -> None:
        self.payloads = list(payloads or [])
        self.seen: list[dict[str, Any]] = []

    async def propose(self, *, name: str, args: dict[str, Any], run_id: str) -> dict[str, Any]:
        self.seen.append({"name": name, "args": args})
        payload = (
            self.payloads[min(len(self.seen) - 1, len(self.payloads) - 1)]
            if self.payloads
            else ""
        )
        return {"result": payload}


async def _noop_emit(_type: str, _payload: dict) -> None:
    return None


def _controller(model: Any, store: Any, tools: Any) -> RunController:
    return RunController(
        store,
        model,
        emit=_noop_emit,
        tools=tools,
        cognition=None,
        max_tool_rounds=3,
    )


@pytest_asyncio.fixture
async def engine(tmp_path: Any):
    eng = await create_engine(tmp_path / "state.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def store(engine: AsyncEngine):
    from sora.application.conversation import ConversationStore

    cs = ConversationStore(engine)
    await cs.ensure_schema()
    return cs


def _tool_content(model: _ToolLoopModel) -> str:
    assert model.tool_messages, "the model never received a tool message"
    return model.tool_messages[-1]


# --- the budget -------------------------------------------------------------


async def test_a_small_result_is_passed_in_full(store: Any) -> None:
    """Under the bound, nothing changes: the model reads the whole result."""

    payload = "一条普通结果"
    tools = _EchoToolRuntime([payload])
    model = _ToolLoopModel([_tool_call("c1", {"q": "x"})])
    runs = _controller(model, store, tools)
    started = await runs.send(conversation_id=None, text="查一下")
    await runs._active[started["run_id"]].task
    content = _tool_content(model)
    assert payload in content
    assert "预览" not in content


async def test_a_result_over_budget_becomes_a_preview_with_a_pointer(
    store: Any,
) -> None:
    """A huge result is bounded, and the preview says the rest is retrievable.

    Truncating silently would lie by omission -- the model would answer from
    partial data knowing nothing was missing. The pointer anchors to the
    evidence the ledger commit already wrote.
    """

    big = "很" * 40_000  # ~10k estimated tokens
    tools = _EchoToolRuntime([big])
    model = _ToolLoopModel([_tool_call("c1", {"q": "x"})])
    runs = _controller(model, store, tools)
    started = await runs.send(conversation_id=None, text="查一下")
    await runs._active[started["run_id"]].task
    content = _tool_content(model)
    # The wire copy is bounded: a small fraction of the original.
    assert len(content) < 2_000, f"the tool message was not bounded: {len(content)} chars"
    # It says it is a preview and how the rest is reachable.
    assert "预览" in content
    assert "取回" in content
    assert content.index("预览") < content.index("取回")


# --- the repeat nudge --------------------------------------------------------


async def test_the_same_tool_and_args_called_repeatedly_get_a_nudge(
    store: Any,
) -> None:
    """A repeated identical call is TOLD it repeats, in words beside its result.

    A model that re-calls the same tool with the same arguments is burning
    rounds (the product caps them at 3) and re-reading the same bytes. The
    nudge is advisory -- it never blocks the call -- because the loop's cap
    already bounds the damage and a hard block could trap a legitimately
    idempotent retry.
    """

    tools = _EchoToolRuntime(["同一个结果"])
    calls = [
        _tool_call("c1", {"q": "同一个"}),
        _tool_call("c2", {"q": "同一个"}),
        _tool_call("c3", {"q": "同一个"}),
    ]
    model = _ToolLoopModel(calls)
    runs = _controller(model, store, tools)
    started = await runs.send(conversation_id=None, text="反复查")
    await runs._active[started["run_id"]].task
    assert len(model.tool_messages) >= 3, "the loop stopped before the third call"
    # The model re-receives all prior tool messages every round, so the nudged
    # copy of c2's result shows up from the third round's view onward.
    assert any("已经调用过" in message for message in model.tool_messages), (
        "no repeated call was ever told it repeats"
    )
    # The FIRST call's original message carried no nudge: a first call must
    # not be scolded.
    assert "已经调用过" not in model.tool_messages[0]


async def test_a_changed_argument_does_not_nudge(store: Any) -> None:
    """Same tool, DIFFERENT args: that is a genuine new query, not a loop."""

    tools = _EchoToolRuntime(["结果一", "结果二"])
    model = _ToolLoopModel([
        _tool_call("c1", {"q": "一"}),
        _tool_call("c2", {"q": "二"}),
    ])
    runs = _controller(model, store, tools)
    started = await runs.send(conversation_id=None, text="查两次")
    await runs._active[started["run_id"]].task
    assert model.tool_messages, "no tool message reached the model"
    for message in model.tool_messages:
        assert "已经调用过" not in message, (
            "a genuinely new query was told it repeats"
        )


def test_the_pointer_names_the_evidence_when_one_exists() -> None:
    """With a ledger commit, the preview points at the retrievable anchor.

    cognition=None (the integration path above) still bounds the wire copy,
    but the precise pointer exists only when the evidence was committed --
    so the unit that owns the wording is tested with one directly.
    """

    runs = RunController.__new__(RunController)
    message = runs._tool_message_content(
        {"call_id": "c", "name": "echo", "args": {}, "result": "很" * 40_000,
         "_evidence_id": "ev-123"}
    )
    assert "evidence:ev-123" in message
    assert "result_preview" in message
    assert len(message) < 2_000


def test_the_repeat_nudge_survives_the_preview_path() -> None:
    """大 payload 上的重复调用正是劝退要拦的循环，预览不能把劝退语截没。"""

    runs = RunController.__new__(RunController)
    nudge = (
        "（这个工具、这些参数你在本回合已经调用过，结果已在上方；"
        "若非必要，请直接使用已有结果。）"
    )
    message = runs._tool_message_content(
        {"call_id": "c", "name": "echo", "args": {}, "result": "很" * 40_000},
        nudge=nudge,
    )
    assert "预览" in message
    assert "已经调用过" in message, "the truncated record dropped the repeat nudge"
    assert len(message) < 2_000


async def test_a_repeated_big_result_carries_the_nudge_through_the_loop(
    store: Any,
) -> None:
    """同参重复调用一个超预算结果：模型收到的预览旁边有劝退语。"""

    big = "很" * 40_000
    tools = _EchoToolRuntime([big])
    model = _ToolLoopModel([
        _tool_call("c1", {"q": "同一个"}),
        _tool_call("c2", {"q": "同一个"}),
    ])
    runs = _controller(model, store, tools)
    started = await runs.send(conversation_id=None, text="反复查大结果")
    await runs._active[started["run_id"]].task
    assert len(model.tool_messages) >= 2
    nudged_previews = [
        message
        for message in model.tool_messages
        if "预览" in message and "已经调用过" in message
    ]
    assert nudged_previews, "the repeated over-budget call never received the nudge"
    assert "已经调用过" not in model.tool_messages[0]
