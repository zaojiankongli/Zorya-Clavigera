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


# ---------------------------------------------------------------------------
# The diagnostic surface must agree with the model's actual tool face.
#
# Regression: `_ToolRegistryAdapter` read `registry.visible_names()` (the
# synchronous check_fn world) while the capability gate lives on ToolRuntime
# and is async. The catalog protocol is sync by design, so the adapter never
# consulted the gate and reported capability-gated tools as visible -- the
# settings panel said "she can use this" about a tool the model could not see,
# the exact inversion the catalog exists to prevent.
# ---------------------------------------------------------------------------


async def test_catalog_diagnostics_agree_with_the_model_schema(
    store, events, tmp_path: Path
) -> None:
    """`healthy` must equal the number of tools the model actually receives.

    This is the assertion the old adapter would have failed: it reported the
    raw registry's count (2) while the model saw 1.
    """
    from sora.capability.assembly import _ToolRegistryAdapter

    out, emit = events
    reg = ToolRegistry()
    reg.register(_gated_spec("net.fetch"))
    reg.register(
        ToolSpec(
            name="free_tool",
            toolset="net",
            risk="low",
            requires_approval=False,
            description="不受门控",
            parameters={"type": "object", "properties": {}},
            handler=_echo,
        )
    )
    skills = SkillGrowthStore(store._engine)
    tools = ToolRuntime(store, emit, data_dir=tmp_path, registry=reg, skills=skills)
    adapter = _ToolRegistryAdapter(reg, tools)

    defs = await tools.visible_openai_tool_defs()
    assert adapter.healthy_count() == len(defs), "diagnostic count diverged from the model schema"
    rows = {r["tool"]: r["visible"] for r in adapter.diagnostics()}
    assert rows == {"free_tool": True, "web_fetch": False}
    # entries counts existence, which is a different question from visibility.
    assert adapter.entries() == 2


async def test_catalog_diagnostics_follow_the_capability_turning_on(
    store, events, tmp_path: Path
) -> None:
    """Enabling the capability must move BOTH the schema and the count."""
    from sora.capability.assembly import _ToolRegistryAdapter

    out, emit = events
    reg = ToolRegistry()
    reg.register(_gated_spec("net.fetch"))
    skills = SkillGrowthStore(store._engine)
    tools = ToolRuntime(store, emit, data_dir=tmp_path, registry=reg, skills=skills)
    adapter = _ToolRegistryAdapter(reg, tools)

    defs_before = await tools.visible_openai_tool_defs()
    assert adapter.healthy_count() == len(defs_before) == 0
    await skills.register_capability(name="net.fetch", enabled=True)
    # The snapshot is published by the visibility read, so read it FIRST and
    # then compare -- evaluating healthy_count() before any read would compare
    # against "not computed yet" (see the ordering test below).
    defs_after = await tools.visible_openai_tool_defs()
    assert adapter.healthy_count() == len(defs_after) == 1


async def test_stale_snapshot_is_why_the_adapter_must_be_read_after_a_turn(
    store, events, tmp_path: Path
) -> None:
    """Pin the ordering contract that made the regression invisible.

    ``hidden_tool_names()`` publishes on each visibility read, so a caller that
    asks for the count *before* any read sees the pre-computation reading. That
    is deliberate (startup calls ``refresh_visibility()`` once for this reason),
    but it must be pinned: reading the count first and assuming it is current is
    exactly how a diagnostic can silently disagree with the model schema.
    """
    from sora.capability.assembly import _ToolRegistryAdapter

    out, emit = events
    reg = ToolRegistry()
    reg.register(_gated_spec("net.fetch"))
    skills = SkillGrowthStore(store._engine)
    tools = ToolRuntime(store, emit, data_dir=tmp_path, registry=reg, skills=skills)
    adapter = _ToolRegistryAdapter(reg, tools)

    # Before any read: the gate has not run, so the adapter cannot know.
    assert adapter.healthy_count() == 1
    # Startup does this once so the settings panel is truthful immediately.
    await tools.refresh_visibility()
    assert adapter.healthy_count() == 0


async def test_adapter_without_runtime_does_not_invent_a_gate(
    store, events, tmp_path: Path
) -> None:
    """No runtime means no gate to consult: report the registry honestly.

    A bare adapter must not pretend it applied capability gating it cannot see.
    """
    from sora.capability.assembly import _ToolRegistryAdapter

    reg = ToolRegistry()
    reg.register(_gated_spec("net.fetch"))
    adapter = _ToolRegistryAdapter(reg)
    assert adapter.healthy_count() == 1, "no runtime -> no gate -> registry view stands"
    assert adapter.diagnostics() == [{"tool": "web_fetch", "visible": True}]


async def test_hidden_names_are_empty_before_the_first_visibility_read(
    store, events, tmp_path: Path
) -> None:
    """"Not computed yet" must not read as "nothing is hidden"."""
    out, emit = events
    reg = ToolRegistry()
    reg.register(_gated_spec("net.fetch"))
    skills = SkillGrowthStore(store._engine)
    tools = ToolRuntime(store, emit, data_dir=tmp_path, registry=reg, skills=skills)
    assert tools.hidden_tool_names() == frozenset(), "published reading starts empty by design"
    await tools.refresh_visibility()
    assert tools.hidden_tool_names() == frozenset({"web_fetch"})


def test_declaring_a_capability_does_not_silently_skip_the_drift_half() -> None:
    """Two halves of one guarantee: visibility AND drift detection.

    §3 gives a capability-bound tool a visibility gate, and `refresh_visibility`
    implements it. §10 requires the *opposite* direction too: when the tool's
    schema moves under a verified capability, the capability must be suspended.

    Only the first is reachable today. This asserts they arrive together: the
    moment a builtin spec declares `capability=`, `revalidate_schema` must have a
    production caller, or the declaration buys a guarantee that cannot fire.

    NOT a claim that the current state is wrong -- it is a claim about what must
    change together. See the spec note named above for the full evidence and for
    the three product decisions that closing it requires.
    """
    import ast

    src_root = Path(__file__).resolve().parents[1] / "core" / "src" / "sora"
    tools_src = src_root / "capability" / "tools.py"
    tree = ast.parse(tools_src.read_text(encoding="utf-8"))

    declared: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fname = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        if fname != "ToolSpec":
            continue
        for kw in node.keywords:
            if kw.arg != "capability":
                continue
            # `capability=None` is the default spelled out; anything else binds.
            if isinstance(kw.value, ast.Constant) and kw.value.value is None:
                continue
            declared.append(f"tools.py:{node.lineno}")

    if not declared:
        # Today's state: no builtin tool is gated on a capability, so both halves
        # are dormant together and there is nothing to mismatch. Recorded rather
        # than skipped, so the reason is visible in the output.
        print(
            "no builtin tool declares a capability; the visibility gate and the"
            " drift check are both dormant (measured 2026-10-18)"
        )
        return

    # Real call sites only. The first version tested `"revalidate_schema" in line
    # and "def " not in line`, which counted a COMMENT in skills.py ("#: the first
    # `revalidate_schema` against any real tool schema ...") as a caller -- so the
    # assertion passed vacuously and the control that binds a capability stayed
    # GREEN. Measured. An AST Call node cannot be faked by prose.
    callers: list[str] = []
    for py in sorted(src_root.rglob("*.py")):
        try:
            module = ast.parse(py.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        for node in ast.walk(module):
            if not isinstance(node, ast.Call):
                continue
            fname = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if fname == "revalidate_schema":
                callers.append(f"{py.relative_to(src_root).as_posix()}:{node.lineno}")

    assert callers, (
        f"these tools now declare a capability: {declared} -- so a tool bound to a"
        " capability would be hidden when that capability is disabled (the"
        " visibility half works), while a tool whose SCHEMA moved would keep its"
        " capability enabled and stay claimable (the drift half never runs:"
        " `revalidate_schema` has no production caller). Wire the drift half, or"
        " record why the capability cannot be tool-backed."
    )
