# R5 的门禁：桌面动作的批准链、幂等与审计。
#
# 四条不变量：越界的参数到不了执行器；需要批准的动作没有批准就到不了执行器；
# 同一个 action_id 执行一次；每一次尝试都留下痕迹。

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from sora.capability.desktop_actions import DESKTOP_ACTIONS, DesktopActionGate
from sora.ports.desktop import (
    ACTION_KINDS,
    MAX_KEYS,
    MAX_TYPE_CHARS,
    MAX_WINDOW_TITLE_CHARS,
    DesktopAction,
    DesktopResult,
)


class FixedClock:
    def now(self) -> datetime:
        return datetime(2026, 11, 12, 21, 0, tzinfo=UTC)


class FakePort:
    """一个会记账的执行器。它不碰窗口，只记录被要求做什么。"""

    def __init__(self, *, available: bool = True, ok: bool = True) -> None:
        self.available = available
        self.ok = ok
        self.calls: list[DesktopAction] = []

    async def apply(self, action: DesktopAction) -> DesktopResult:
        self.calls.append(action)
        return DesktopResult(ok=self.ok, detail="done" if self.ok else "boom", data={})


def _gate(port: FakePort, **kwargs) -> DesktopActionGate:
    return DesktopActionGate(port, clock=FixedClock(), **kwargs)


def _action(kind: str, action_id: str = "a-1", **payload) -> DesktopAction:
    return DesktopAction(action_id=action_id, kind=kind, payload=payload)


def test_the_declared_kinds_and_the_specs_stay_in_step() -> None:
    assert set(ACTION_KINDS) == set(DESKTOP_ACTIONS)
    for spec in DESKTOP_ACTIONS.values():
        assert spec.kind in ACTION_KINDS
        assert spec.description.strip()


def test_the_action_reports_its_own_bounds() -> None:
    """上限由数据载体自己回答：绕过门直接拿 DesktopAction 的调用方也问得到。"""

    assert _action("screenshot").payload_problem is None
    assert _action("type_text").payload_problem == "缺少要输入的文字"
    assert _action("press_keys", keys=["ctrl", "s"]).payload_problem is None
    assert _action("press_keys", keys=[""]).payload_problem is not None
    assert _action("focus_window", title="记" * 500).payload_problem is not None


def test_an_unknown_kind_is_refused_at_construction() -> None:
    with pytest.raises(ValueError):
        DesktopAction(action_id="a-1", kind="format_disk")
    with pytest.raises(ValueError):
        DesktopAction(action_id="  ", kind="screenshot")


@pytest.mark.asyncio
async def test_an_approved_action_reaches_the_executor_once() -> None:
    port = FakePort()
    gate = _gate(port)
    result = await gate.apply(_action("screenshot"), approved=True)
    assert result["outcome"] == "applied"
    assert len(port.calls) == 1
    assert gate.counters["applied"] == 1


@pytest.mark.asyncio
async def test_an_unapproved_action_never_reaches_the_executor() -> None:
    port = FakePort()
    gate = _gate(port)
    result = await gate.apply(_action("type_text", text="你好"))
    assert result["outcome"] == "needs_approval"
    assert port.calls == []
    assert gate.counters["needs_approval"] == 1


@pytest.mark.asyncio
async def test_the_same_action_id_runs_once() -> None:
    port = FakePort()
    gate = _gate(port)
    first = await gate.apply(_action("screenshot"), approved=True)
    second = await gate.apply(_action("screenshot"), approved=True)
    assert first["outcome"] == "applied"
    assert second["outcome"] == "duplicate"
    assert second["duplicate"] is True
    assert second["detail"] == first["detail"]
    assert len(port.calls) == 1
    assert gate.counters["duplicate"] == 1


@pytest.mark.asyncio
async def test_a_failed_action_is_recorded_and_replayed_as_duplicate() -> None:
    port = FakePort(ok=False)
    gate = _gate(port)
    first = await gate.apply(_action("focus_window", title="记事本"), approved=True)
    assert first["outcome"] == "failed"
    assert gate.counters["failed"] == 1
    replay = await gate.apply(_action("focus_window", title="记事本"), approved=True)
    assert replay["outcome"] == "duplicate"
    assert len(port.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "action",
    [
        _action("focus_window"),
        _action("focus_window", title="长" * (MAX_WINDOW_TITLE_CHARS + 1)),
        _action("press_keys"),
        _action("press_keys", keys=["ctrl", "s", "x"] * (MAX_KEYS + 1)),
        _action("press_keys", keys=[""]),
        _action("type_text"),
        _action("type_text", text="字" * (MAX_TYPE_CHARS + 1)),
    ],
)
async def test_out_of_bounds_payloads_never_reach_the_executor(action) -> None:
    port = FakePort()
    gate = _gate(port)
    result = await gate.apply(action, approved=True)
    assert result["outcome"] == "refused_invalid"
    assert port.calls == []
    assert gate.counters["refused_invalid"] == 1


@pytest.mark.asyncio
async def test_without_an_executor_nothing_is_attempted() -> None:
    port = FakePort(available=False)
    gate = _gate(port)
    result = await gate.apply(_action("screenshot"), approved=True)
    assert result["outcome"] == "unavailable"
    assert port.calls == []
    assert gate.stats()["available"] is False


@pytest.mark.asyncio
async def test_every_attempt_lands_in_the_audit() -> None:
    port = FakePort()
    gate = _gate(port)
    await gate.apply(_action("type_text", action_id="a-1", text="你好"))
    await gate.apply(_action("screenshot", action_id="a-2"), approved=True)
    entries = gate.audit_entries()
    assert [entry["outcome"] for entry in entries] == ["needs_approval", "applied"]
    assert [entry["action_id"] for entry in entries] == ["a-1", "a-2"]
    assert entries[0]["at"] == "2026-11-12T21:00:00+00:00"


@pytest.mark.asyncio
async def test_the_idempotency_table_is_bounded_too() -> None:
    """快照表与审计表都要有上限：一个一直换 id 的调用方不该把内存撑爆。"""

    port = FakePort()
    gate = _gate(port, audit_size=2)
    for index in range(3):
        await gate.apply(_action("screenshot", action_id=f"a-{index}"), approved=True)
    # 最旧的一条被挤掉，于是它可以再执行一次。
    replay = await gate.apply(_action("screenshot", action_id="a-0"), approved=True)
    assert replay["outcome"] == "applied"
    assert len(port.calls) == 4


@pytest.mark.asyncio
async def test_two_concurrent_calls_of_one_action_id_run_once() -> None:
    """判空与执行之间隔着 await：并发调用不能把同一段文字输入两遍。"""

    import asyncio

    class SlowPort(FakePort):
        def __init__(self) -> None:
            super().__init__()
            self.entered = asyncio.Event()
            self.release = asyncio.Event()

        async def apply(self, action: DesktopAction) -> DesktopResult:
            self.calls.append(action)
            self.entered.set()
            await self.release.wait()
            return DesktopResult(ok=True, detail="done", data={})

    port = SlowPort()
    gate = _gate(port)
    action = _action("screenshot")
    first = asyncio.create_task(gate.apply(action, approved=True))
    await port.entered.wait()
    second = await gate.apply(action, approved=True)
    assert second["outcome"] == "duplicate"
    port.release.set()
    assert (await first)["outcome"] == "applied"
    assert len(port.calls) == 1


@pytest.mark.asyncio
async def test_the_audit_is_bounded() -> None:
    port = FakePort()
    gate = _gate(port, audit_size=2)
    for index in range(4):
        await gate.apply(_action("screenshot", action_id=f"a-{index}"), approved=True)
    assert len(gate.audit_entries()) == 2
    assert gate.stats()["audit"] == 2
