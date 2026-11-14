# R5b 的门禁：桌面动作进工具面。
#
# 两条不变量：没有执行器时工具整体隐藏（模型看不见）；执行器在时两个工具都要求
# 批准，并且走的是同一个门（幂等与审计照旧）。

from __future__ import annotations

import pytest

from sora.capability.desktop_actions import DesktopActionGate, desktop_tool_specs
from sora.capability.tools import ToolRegistry, ToolsetSpec
from sora.ports.desktop import DesktopResult


class FixedClock:
    def now(self):
        from datetime import UTC, datetime

        return datetime(2026, 11, 12, 22, 0, tzinfo=UTC)


class FakePort:
    def __init__(self, *, available: bool) -> None:
        self.available = available
        self.calls: list[str] = []

    async def apply(self, action) -> DesktopResult:
        self.calls.append(action.kind)
        return DesktopResult(ok=True, detail="done", data={"kind": action.kind})


def _registry(gate: DesktopActionGate) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register_toolset(
        ToolsetSpec(
            name="desktop",
            description="操作桌面与看屏幕（需要批准）",
            tools=("desktop_act", "desktop_look"),
        )
    )
    for spec in desktop_tool_specs(gate):
        assert registry.register(spec) is True
    return registry


def test_the_specs_declare_the_risk_and_the_approval() -> None:
    gate = DesktopActionGate(FakePort(available=False), clock=FixedClock())
    specs = {spec.name: spec for spec in desktop_tool_specs(gate)}
    assert set(specs) == {"desktop_act", "desktop_look"}
    assert specs["desktop_act"].risk == "high"
    assert specs["desktop_look"].risk == "medium"
    for spec in specs.values():
        assert spec.requires_approval is True
        assert spec.toolset == "desktop"


def test_without_an_executor_both_tools_are_hidden() -> None:
    gate = DesktopActionGate(FakePort(available=False), clock=FixedClock())
    registry = _registry(gate)
    assert registry.visible_names() == ()


def test_with_an_executor_both_tools_appear() -> None:
    gate = DesktopActionGate(FakePort(available=True), clock=FixedClock())
    registry = _registry(gate)
    assert set(registry.visible_names()) == {"desktop_act", "desktop_look"}


@pytest.mark.asyncio
async def test_the_act_handler_goes_through_the_gate() -> None:
    port = FakePort(available=True)
    gate = DesktopActionGate(port, clock=FixedClock())
    spec = {spec.name: spec for spec in desktop_tool_specs(gate)}["desktop_act"]

    first = await spec.handler(
        {
            "action_id": "t-1",
            "kind": "type_text",
            "text": "你好",
        },
        tool_approval="granted",
    )
    assert first["outcome"] == "applied"
    assert port.calls == ["type_text"]

    replay = await spec.handler(
        {
            "action_id": "t-1",
            "kind": "type_text",
            "text": "你好",
        },
        tool_approval="granted",
    )
    assert replay["outcome"] == "duplicate"
    assert port.calls == ["type_text"]


@pytest.mark.asyncio
async def test_the_look_handler_uses_the_screenshot_kind() -> None:
    port = FakePort(available=True)
    gate = DesktopActionGate(port, clock=FixedClock())
    spec = {spec.name: spec for spec in desktop_tool_specs(gate)}["desktop_look"]

    result = await spec.handler({"action_id": "look-1"}, tool_approval="granted")
    assert result["outcome"] == "applied"
    assert port.calls == ["screenshot"]


@pytest.mark.asyncio
async def test_an_undeclared_kind_is_recorded_as_refused() -> None:
    """模型把 kind 拼错时必须在审计里留痕，而不是冒成一次通用工具失败。"""

    gate = DesktopActionGate(FakePort(available=True), clock=FixedClock())
    spec = {spec.name: spec for spec in desktop_tool_specs(gate)}["desktop_act"]
    result = await spec.handler({"action_id": "t-2", "kind": "format_disk"})
    assert result["outcome"] == "refused_invalid"
    assert gate.counters["refused_invalid"] == 1
    assert gate.audit_entries()[-1]["kind"] == "format_disk"


@pytest.mark.asyncio
async def test_a_missing_approval_stops_at_the_gate() -> None:
    """直接调 handler 的调用方拿不到运行时的批准状态：高风险动作不许静默执行。"""

    port = FakePort(available=True)
    gate = DesktopActionGate(port, clock=FixedClock())
    spec = {spec.name: spec for spec in desktop_tool_specs(gate)}["desktop_act"]
    result = await spec.handler({"action_id": "t-3", "kind": "type_text", "text": "你好"})
    assert result["outcome"] == "needs_approval"
    assert port.calls == []
