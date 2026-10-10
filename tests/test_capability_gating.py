"""Capability-gated tool visibility (Hermes ch11 × Sora skill-growth).

Design: docs/compose/spec/hermes-inspired-tool-registry-20261010.md §6 queue
item 2. Spec: docs/spec/capability-skill-growth-v1.md -- "能力来自内建模块…
不由 LLM 自报", Tool Runtime owns real availability.

The gate is fail-closed three ways: a capability that was never registered
hides its tool, a registered-but-disabled capability hides it, and an
unreadable capability state hides it. Only an explicitly enabled capability
row exposes the tool to the model. Tools without a capability binding
(the built-ins) are never gated by this layer.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.capability.skills import SkillGrowthStore
from sora.capability.tools import (
    ToolRegistry,
    ToolRuntime,
    ToolSpec,
    build_default_registry,
)
from sora.ports.model import ModelChunk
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


async def _echo(args: dict[str, Any], **runtime: Any) -> Any:
    return {"echo": args}


def _gated_spec(capability: str | None) -> ToolSpec:
    return ToolSpec(
        name="web_fetch",
        toolset="net",
        risk="medium",
        requires_approval=True,
        description="抓取网页（受能力门控）",
        parameters={"type": "object", "properties": {"url": {"type": "string"}}},
        handler=_echo,
        capability=capability,
    )


async def test_unregistered_capability_hides_tool(store, events, tmp_path: Path) -> None:
    out, emit = events
    reg = build_default_registry()
    reg.register(_gated_spec("net.fetch"))
    skills = SkillGrowthStore(store._engine)
    tools = ToolRuntime(store, emit, data_dir=tmp_path, registry=reg, skills=skills)
    defs = await tools.visible_openai_tool_defs()
    names = {d["function"]["name"] for d in defs}
    assert "web_fetch" not in names, "fail-closed: never-registered capability must hide tool"
    # Built-ins are ungated and survive.
    assert {"notify", "open_link", "save_note"} <= names


async def test_disabled_then_enabled_capability(store, events, tmp_path: Path) -> None:
    out, emit = events
    reg = build_default_registry()
    reg.register(_gated_spec("net.fetch"))
    skills = SkillGrowthStore(store._engine)
    tools = ToolRuntime(store, emit, data_dir=tmp_path, registry=reg, skills=skills)

    await skills.register_capability(name="net.fetch", enabled=False)
    names = {d["function"]["name"] for d in await tools.visible_openai_tool_defs()}
    assert "web_fetch" not in names

    await skills.register_capability(name="net.fetch", version="2", enabled=True)
    names = {d["function"]["name"] for d in await tools.visible_openai_tool_defs()}
    # register_capability inserts a second row; the gate must see the enabled one.
    assert "web_fetch" in names

    manifest_names = {t["name"] for t in await tools.visible_manifest()}
    assert "web_fetch" in manifest_names
    gated = next(t for t in await tools.visible_manifest() if t["name"] == "web_fetch")
    assert gated["capability"] == "net.fetch"


async def test_unreadable_capability_state_fails_closed(store, events, tmp_path: Path) -> None:
    out, emit = events

    class BrokenSkills:
        async def capability_enabled(self, name: str) -> bool:
            raise RuntimeError("db gone")

    reg = build_default_registry()
    reg.register(_gated_spec("net.fetch"))
    tools = ToolRuntime(
        store, emit, data_dir=tmp_path, registry=reg, skills=BrokenSkills()
    )
    names = {d["function"]["name"] for d in await tools.visible_openai_tool_defs()}
    assert "web_fetch" not in names
    assert {"notify", "open_link", "save_note"} <= names


async def test_no_skills_store_preserves_legacy_visibility(
    store, events, tmp_path: Path
) -> None:
    out, emit = events
    reg = build_default_registry()
    reg.register(_gated_spec("net.fetch"))
    tools = ToolRuntime(store, emit, data_dir=tmp_path, registry=reg)
    names = {d["function"]["name"] for d in await tools.visible_openai_tool_defs()}
    assert "web_fetch" in names, "without a skills store the gate is inert (legacy shape)"


class _RecordingModel:
    profile_id = "openai-compatible-default"
    supports_tools = True

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def stream(self, *, system, history, user_text, tools=None):
        self.calls.append({"tools": tools})
        yield ModelChunk(text="好。", done=True)


async def test_run_controller_sends_only_visible_tools(
    store, events, tmp_path: Path
) -> None:
    """End-to-end: what the model receives is the capability-gated list."""
    out, emit = events
    reg = build_default_registry()
    reg.register(_gated_spec("net.fetch"))
    skills = SkillGrowthStore(store._engine)
    await skills.register_capability(name="net.fetch", enabled=False)
    tools = ToolRuntime(store, emit, data_dir=tmp_path, registry=reg, skills=skills)
    model = _RecordingModel()
    runs = RunController(store, model, emit=emit, tools=tools)
    started = await runs.send(conversation_id=None, text="帮我抓个网页")
    await runs._active[started["run_id"]].task

    sent = {d["function"]["name"] for d in model.calls[0]["tools"]}
    assert "web_fetch" not in sent, "disabled capability leaked into the model schema"
    assert {"notify", "open_link", "save_note"} <= sent


async def test_registration_existence_is_not_visibility(
    store, events, tmp_path: Path
) -> None:
    """The Hermes existence/visibility split, pinned for the capability layer.

    A gated-away tool is hidden from the schema, but a direct propose (IPC /
    user-initiated) still resolves through registration. Hiding is about what
    the model may *autonomously* reach for, not about deleting the capability.
    """
    out, emit = events
    reg = ToolRegistry()
    reg.register(_gated_spec("net.fetch"))
    skills = SkillGrowthStore(store._engine)
    tools = ToolRuntime(store, emit, data_dir=tmp_path, registry=reg, skills=skills)
    assert await tools.visible_openai_tool_defs() == []
    prop = await tools.propose(
        name="web_fetch", args={"url": "https://e.com"}, idempotency_key="gated-1"
    )
    assert prop["state"] == "proposed"
    res = await tools.approve(prop["operation_id"])
    assert res["state"] == "succeeded"
