# G1：画面感知的周期驱动。
#
# 感知自己会抓一帧，但总得有人在正确的时间去叫它。心跳比抓取间隔密得多，所以
# 这一层按 perception.interval_s 自己节流。这里用真实的生产者注册表与真实的心跳
# 解析路径验证：有感知时它每到一个间隔抓一次，没感知时整条跳过。

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from typing import Any

from sora.application.perception import PerceptionLoop
from sora.application.producers import ProducerRegistry, ProducerSpec
from sora.capability.desktop_actions import DesktopActionGate
from sora.ports.desktop import DesktopResult


class FixedClock:
    def __init__(self, moment: datetime) -> None:
        self.moment = moment

    def now(self) -> datetime:
        return self.moment


class _ScreenPort:
    def __init__(self) -> None:
        self.calls = 0

    @property
    def available(self) -> bool:
        return True

    async def apply(self, action):  # noqa: ANN001
        self.calls += 1
        return DesktopResult(
            ok=True,
            detail="applied",
            data={
                "media_type": "image/png",
                "width": 1280,
                "height": 720,
                "image_base64": base64.b64encode(f"frame-{self.calls}".encode()).decode(),
            },
        )


class _DownPort:
    @property
    def available(self) -> bool:
        return False

    async def apply(self, action):  # noqa: ANN001
        raise AssertionError("没有执行器时不该被调用")


class _Context:
    """生产者解析只读 ctx 的属性，所以一个简单对象就够。"""

    def __init__(self, perception: Any | None) -> None:
        self.perception = perception


def _registry(captured: list[datetime]) -> ProducerRegistry:
    """与 app.py 同构的节流：到点才抓，没到点返回空报告。"""

    state: dict[str, datetime] = {}

    async def handler(now, perception):  # noqa: ANN001
        from sora.application.life_loop import ProducerReport

        if not perception.available:
            return ProducerReport()
        last = state.get("last_at")
        if last is not None and (now - last).total_seconds() < perception.interval_s:
            return ProducerReport()
        state["last_at"] = now
        captured.append(now)
        await perception.capture_once()
        return ProducerReport()

    return ProducerRegistry().register(
        ProducerSpec(
            producer_id="perception_capture",
            handler=handler,
            requires=("perception",),
        )
    )


def _perception(interval_s: float = 2.0, port: Any | None = None) -> PerceptionLoop:
    clock = FixedClock(datetime(2026, 11, 12, 12, 0, tzinfo=UTC))
    return PerceptionLoop(
        DesktopActionGate(port or _ScreenPort(), clock=clock),
        clock=clock,
        interval_s=interval_s,
    )


async def _drive(registry: ProducerRegistry, ctx: Any, *, ticks: int, step_s: int) -> None:
    moment = datetime(2026, 11, 12, 12, 0, tzinfo=UTC)
    for index in range(ticks):
        now = moment + timedelta(seconds=step_s * index)
        for _spec, deps in registry.resolve(ctx):
            await _spec.handler(now=now, **deps)


async def test_the_producer_captures_once_per_interval() -> None:
    captured: list[datetime] = []
    registry = _registry(captured)
    perception = _perception(interval_s=2.0)
    # 心跳十秒一次、抓取两秒一次：心跳更稀，于是每次心跳都该抓一次。
    await _drive(registry, _Context(perception), ticks=4, step_s=10)
    assert len(captured) == 4
    assert perception.state.captures == 4


async def test_ticks_inside_the_interval_do_not_capture() -> None:
    captured: list[datetime] = []
    registry = _registry(captured)
    perception = _perception(interval_s=30.0)
    # 心跳两秒一次、抓取三十秒一次：只有第一次该抓。
    await _drive(registry, _Context(perception), ticks=5, step_s=2)
    assert len(captured) == 1
    assert perception.state.captures == 1


async def test_a_missing_perception_skips_the_producer_entirely() -> None:
    captured: list[datetime] = []
    registry = _registry(captured)
    # requires=("perception",) 且 ctx 上是 None：解析阶段就把它剔掉。
    resolved = registry.resolve(_Context(None))
    assert resolved == []
    assert captured == []


async def test_no_executor_produces_no_capture() -> None:
    captured: list[datetime] = []
    registry = _registry(captured)
    perception = _perception(port=_DownPort())
    # 感知存在但端口不可用：解析仍然通过（属性不是 None），handler 里跳过。
    await _drive(registry, _Context(perception), ticks=3, step_s=10)
    assert perception.state.captures == 0
    # 跳过发生在调用抓取之前，所以没有抓取尝试也就没有失败记录：
    # 这件事由诊断面的 available 表达，不需要在这里编一条错误。
    assert perception.state.last_error == ""
    assert perception.status()["available"] is False


async def test_a_capture_failure_does_not_become_a_candidate() -> None:
    captured: list[datetime] = []
    registry = _registry(captured)

    class _FailingPort(_ScreenPort):
        async def apply(self, action):  # noqa: ANN001
            raise AssertionError("unreachable")

    # 端口可用但门里把动作判成失败：报告仍然没有候选。
    class _RefusingGate:
        port_available = True

        async def apply(self, action, *, approved=False):  # noqa: ANN001
            return {"outcome": "failed", "detail": "executor_timeout", "data": {}}

    perception = PerceptionLoop(_RefusingGate(), interval_s=2.0)
    for _spec, deps in registry.resolve(_Context(perception)):
        report = await _spec.handler(now=datetime(2026, 11, 12, 12, 0, tzinfo=UTC), **deps)
        # 抓不到画面是能力问题，不是「她有事要说」。
        assert report.candidates == ()
        assert report.proposed == 0
    assert perception.state.failures == 1
    assert perception.state.last_error == "executor_timeout"
