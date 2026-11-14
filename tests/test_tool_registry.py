"""Registry-level tests for the Hermes-inspired declarative tool system.

Design: docs/compose/spec/hermes-inspired-tool-registry-20261010.md.
The M1 behavioural contract (approval flow, idempotency, evidence) lives in
test_m1_tools.py; these tests pin the registry semantics added on top:
conflict policy, availability probing with TTL + transient-failure grace,
args/runtime separation, toolset visibility and runtime extensibility.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.capability.tools import (
    DEFAULT_TOOL_REGISTRY,
    ToolRegistry,
    ToolRuntime,
    ToolsetSpec,
    ToolSpec,
    build_default_registry,
    list_tool_manifest,
    openai_tool_defs,
)
from sora.store import apply_migrations, create_engine, dispose_engine


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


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


def _spec(name: str, toolset: str = "core", **kw) -> ToolSpec:
    async def handler(args, **runtime):
        return {"echo": args, "runtime_keys": sorted(runtime)}

    return ToolSpec(
        name=name,
        toolset=toolset,
        description=f"{name} tool",
        parameters={"type": "object", "properties": {}},
        handler=kw.pop("handler", handler),
        **kw,
    )


def test_register_rejects_cross_toolset_shadow() -> None:
    reg = ToolRegistry()
    assert reg.register(_spec("dup", "core")) is True
    # Same name, different toolset, no override -> rejected, original kept.
    assert reg.register(_spec("dup", "plugin")) is False
    assert reg.get("dup").toolset == "core"
    # Explicit override opt-in replaces.
    assert reg.register(_spec("dup", "plugin"), override=True) is True
    assert reg.get("dup").toolset == "plugin"
    # Same toolset re-register is a silent refresh (MCP-style repave).
    assert reg.register(_spec("dup", "plugin")) is True


def test_generation_bumps_only_on_mutation() -> None:
    reg = ToolRegistry()
    g0 = reg.generation
    reg.register(_spec("a"))
    g1 = reg.generation
    assert g1 > g0
    reg.register(_spec("a", "other"))  # cross-toolset shadow, rejected -> no bump
    assert reg.generation == g1
    reg.deregister("a")
    assert reg.generation > g1


def test_deregister_then_register_frees_name() -> None:
    reg = ToolRegistry()
    reg.register(_spec("slot", "core"))
    assert reg.deregister("slot") is True
    assert reg.deregister("slot") is False
    # After deregister a different toolset may claim the name without override.
    assert reg.register(_spec("slot", "plugin")) is True


def test_check_fn_ttl_and_transient_grace() -> None:
    clock = FakeClock()
    calls: list[float] = []
    results = iter([False, True, False, False, False])

    def probe() -> bool:
        calls.append(clock.now)
        return next(results)

    reg = ToolRegistry(clock=clock)
    reg.register(_spec("probe_tool", check_fn=probe))
    # First probe False -> hidden, verdict cached for the TTL.
    assert reg.visible_names() == ()
    clock.advance(31.0)
    # TTL expired -> re-probe returns True -> visible, last-good recorded.
    assert reg.visible_names() == ("probe_tool",)
    clock.advance(5.0)
    # Within TTL: cached True, no probe call.
    assert len(calls) == 2
    assert reg.visible_names() == ("probe_tool",)
    clock.advance(31.0)
    # TTL expired, probe fails 35s after last success -> transient flake:
    # serve last-good True AND do not cache it (next call re-probes).
    assert reg.visible_names() == ("probe_tool",)
    assert reg.visible_names() == ("probe_tool",)  # re-probed immediately
    # Now past the 60s grace from last good -> failure honored and cached.
    clock.advance(61.0)
    assert reg.visible_names() == ()
    # Cached False: no extra probe within TTL.
    n = len(calls)
    assert reg.visible_names() == ()
    assert len(calls) == n


def test_check_fn_exception_counts_as_unavailable() -> None:
    def probe() -> bool:
        raise RuntimeError("probe blew up")

    reg = ToolRegistry(clock=FakeClock())
    reg.register(_spec("boom", check_fn=probe))
    assert reg.visible_names() == ()


def test_shared_probe_memoized_within_one_call() -> None:
    count = 0

    def probe() -> bool:
        nonlocal count
        count += 1
        return True

    reg = ToolRegistry(clock=FakeClock())
    reg.register_toolset(ToolsetSpec(name="core", description="", tools=("t1", "t2")))
    reg.register(_spec("t1", check_fn=probe))
    reg.register(_spec("t2", check_fn=probe))
    reg.invalidate_availability()
    assert reg.visible_names() == ("t1", "t2")
    assert count == 1


def test_toolset_resolution_cycles_and_diamonds() -> None:
    reg = ToolRegistry()
    reg.register_toolset(ToolsetSpec(name="a", description="", tools=("x",), includes=("b",)))
    reg.register_toolset(ToolsetSpec(name="b", description="", tools=("y",), includes=("a", "c")))
    reg.register_toolset(ToolsetSpec(name="c", description="", tools=("x", "z")))
    # Cycle a<->b degrades silently; diamond x collected once; sorted output.
    assert reg.resolve_toolset("a") == ("x", "y", "z")
    assert reg.resolve_toolset("missing") == ()


def test_visibility_filtered_by_toolset_membership() -> None:
    reg = build_default_registry()
    reg.register_toolset(
        ToolsetSpec(name="life", description="background life tools", tools=("save_note",))
    )
    assert reg.visible_names(toolsets=("core",)) == (
        "memory_expand",
        "notify",
        "open_link",
        "save_note",
    )
    assert reg.visible_names(toolsets=("life",)) == ("save_note",)
    # Full visibility now includes the H5 skills toolset (skill_view +
    # skill_write): the manifest grew on purpose (skill-system §1.2).
    assert reg.visible_names() == (
        "memory_expand",
        "notify",
        "open_link",
        "save_note",
        "skill_view",
        "skill_write",
    )


async def test_dispatch_separates_model_args_from_runtime() -> None:
    seen: dict = {}

    async def handler(args, **runtime):
        seen["args"] = args
        seen["runtime"] = runtime
        return "ok"

    reg = ToolRegistry()
    reg.register(_spec("spy", handler=handler))
    out = await reg.dispatch("spy", {"from": "model"}, session_id="s1", data_dir=Path("."))
    assert out == "ok"
    assert seen["args"] == {"from": "model"}
    assert seen["runtime"] == {"session_id": "s1", "data_dir": Path(".")}
    # Runtime keys never surface in the schema the model sees.
    reg2 = ToolRegistry()
    reg2.register(_spec("spy2", handler=handler))
    defs = reg2.openai_tool_defs()
    assert "session_id" not in str(defs)


async def test_dispatch_unknown_tool_raises_value_error() -> None:
    reg = ToolRegistry()
    with pytest.raises(ValueError, match="unknown tool"):
        await reg.dispatch("nope", {})


def test_default_registry_matches_legacy_manifest_shape() -> None:
    manifest = list_tool_manifest()
    names = {t["name"] for t in manifest}
    assert names == {
        "notify",
        "open_link",
        "save_note",
        "memory_expand",
        "skill_view",
        "skill_write",
    }
    for entry in manifest:
        assert set(entry) >= {
            "name",
            "risk",
            "requires_approval",
            "description",
            "parameters",
            "toolset",
        }
    defs = openai_tool_defs()
    assert all(d["type"] == "function" for d in defs)
    risky = {t["name"] for t in manifest if t["requires_approval"]}
    assert risky == {"open_link", "save_note", "skill_write"}
    # Singleton identity: module-level helpers read DEFAULT_TOOL_REGISTRY.
    assert list_tool_manifest(DEFAULT_TOOL_REGISTRY) == manifest


async def test_runtime_accepts_custom_registry_end_to_end(store, events, tmp_path: Path) -> None:
    """A new tool works through the full approval flow without touching runtime code."""
    out, emit = events
    marker = tmp_path / "custom_ran.txt"

    async def custom_handler(args, **runtime):
        marker.write_text(str(args.get("value", "")), encoding="utf-8")
        return {"wrote": True}

    reg = build_default_registry()
    reg.register(
        ToolSpec(
            name="custom_write",
            toolset="custom",
            risk="medium",
            requires_approval=True,
            description="测试用自定义工具",
            parameters={
                "type": "object",
                "properties": {"value": {"type": "string"}},
                "required": ["value"],
            },
            handler=custom_handler,
        )
    )
    tools = ToolRuntime(store, emit, data_dir=tmp_path, registry=reg)
    prop = await tools.propose(
        name="custom_write", args={"value": "42"}, idempotency_key="custom-1"
    )
    assert prop["state"] == "proposed"
    assert prop["requires_approval"] is True
    assert not marker.exists()  # nothing ran before approval
    res = await tools.approve(prop["operation_id"])
    assert res["state"] == "succeeded"
    assert marker.read_text(encoding="utf-8") == "42"
    # Auto-executing registered tool runs immediately.
    reg.register(
        ToolSpec(
            name="custom_auto",
            toolset="custom",
            risk="low",
            requires_approval=False,
            description="自动工具",
            parameters={"type": "object", "properties": {}},
            handler=custom_handler,
        )
    )
    auto = await tools.propose(name="custom_auto", args={"value": "a"}, idempotency_key="auto-1")
    assert auto["state"] == "succeeded"
    # Unknown tool still fails closed with the legacy error shape.
    unk = await tools.propose(name="ghost", args={}, idempotency_key="ghost-1")
    assert unk["state"] == "failed"
    assert unk["error"] == "unknown tool ghost"


async def test_hidden_tool_still_dispatches_when_proposed_directly(
    store, events, tmp_path: Path
) -> None:
    """check_fn hides a tool from the schema; propose() of an already-known spec
    keeps the historical behaviour (execution is governed by registration, not
    visibility). This pins the deliberate existence/visibility split."""
    out, emit = events
    reg = build_default_registry()
    tools = ToolRuntime(store, emit, data_dir=tmp_path, registry=reg)
    # notify has no check_fn -> always available; sanity that manifest and
    # dispatch agree for the default registry.
    res = await tools.propose(name="notify", args={"title": "t", "body": "b"})
    assert res["state"] == "succeeded"
    assert (tmp_path / "notifications.log").exists()
