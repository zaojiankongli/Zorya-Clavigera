# G5：播出推进。节目单的分段变成 OBS 的场景。
#
# 这一层是节目单与 OBS 控制之间唯一的连接点：节目单不知道 OBS 存在，OBS 控制不知道
# 节目单存在。测试用真节目单 + 假控制器驱动，四条边界各自钉住。

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sora.application.broadcast_sync import BroadcastSync
from sora.application.programme import ProgrammeRunner


class FakeClock:
    def __init__(self, moment: datetime) -> None:
        self.moment = moment

    def now(self) -> datetime:
        return self.moment


FIXED = datetime(2026, 11, 12, 12, 0, tzinfo=UTC)


def _programme(minutes_in: float = 0.0) -> ProgrammeRunner:
    clock = FakeClock(FIXED)
    return ProgrammeRunner(clock=clock, started_at=FIXED - timedelta(minutes=minutes_in))


class FakeController:
    """记录切过哪些场景；connected 可关。"""

    def __init__(self, *, connected: bool = True, accept: bool = True) -> None:
        self.connected = connected
        self.accept = accept
        self.calls: list[str] = []

    async def switch_scene(self, kind: str) -> dict[str, Any]:
        self.calls.append(kind)
        if not self.accept:
            return {"ok": False, "error": "no_scene_for_kind"}
        return {"ok": True, "error": None, "scene": f"场景-{kind}"}


async def test_a_new_segment_switches_the_scene() -> None:
    programme = _programme()
    controller = FakeController()
    sync = BroadcastSync(programme, controller)
    result = await sync.step(now=FIXED)
    assert result["ok"] is True
    assert result["reason"] == "switched"
    assert result["kind"] == "open"
    assert result["scene"] == "场景-open"
    assert controller.calls == ["open"]


async def test_the_same_segment_is_not_switched_twice() -> None:
    programme = _programme()
    controller = FakeController()
    sync = BroadcastSync(programme, controller)
    await sync.step(now=FIXED)
    again = await sync.step(now=FIXED + timedelta(seconds=10))
    assert again["reason"] == "unchanged"
    assert controller.calls == ["open"], "同一分段不重复切场景"


async def test_crossing_into_the_next_segment_switches_again() -> None:
    programme = _programme()
    controller = FakeController()
    sync = BroadcastSync(programme, controller)
    await sync.step(now=FIXED)
    # 开场 5 分钟之后进入主段一。
    result = await sync.step(now=FIXED + timedelta(minutes=6))
    assert result["kind"] == "talk"
    assert controller.calls == ["open", "talk"]


async def test_a_disconnected_controller_is_not_called() -> None:
    programme = _programme()
    controller = FakeController(connected=False)
    sync = BroadcastSync(programme, controller)
    result = await sync.step(now=FIXED)
    assert result["ok"] is False
    assert result["reason"] == "not_connected"
    assert controller.calls == []


async def test_a_failed_switch_is_reported_and_retried_next_time() -> None:
    programme = _programme()
    controller = FakeController(accept=False)
    sync = BroadcastSync(programme, controller)
    first = await sync.step(now=FIXED)
    assert first["ok"] is False
    assert first["reason"] == "no_scene_for_kind"
    # 失败不记为「已切过」：下一次仍然会尝试。
    second = await sync.step(now=FIXED + timedelta(seconds=5))
    assert second["ok"] is False
    assert controller.calls == ["open", "open"]
    assert sync.counters["failed"] == 2


class _BrokenProgramme:
    def current(self, now):  # noqa: ANN001, ANN201
        raise RuntimeError("programme down")


async def test_a_broken_programme_does_not_raise() -> None:
    controller = FakeController()
    sync = BroadcastSync(_BrokenProgramme(), controller)
    result = await sync.step(now=FIXED)
    assert result["ok"] is False
    assert result["reason"] == "programme_unavailable"
    assert controller.calls == []


async def test_status_names_the_last_switched_kind() -> None:
    programme = _programme()
    sync = BroadcastSync(programme, FakeController())
    assert sync.status()["kind"] is None
    await sync.step(now=FIXED)
    status = sync.status()
    assert status["kind"] == "open"
    assert status["counters"]["switched"] == 1
