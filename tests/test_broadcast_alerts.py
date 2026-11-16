# G5：播出警报。观众池的结构化事件触发 OBS 的警报源。
#
# 四条边界：只处理新事件、只处理新鲜的、自己负责收尾、失败不抛。用真观众池 +
# 假控制器驱动。

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from sora.application.broadcast_alerts import (
    ALERT_VISIBLE_S,
    MAX_AGE_S,
    SEEN_LIMIT,
    BroadcastAlerts,
)
from sora.gateway.audience import AudiencePool


class FakeController:
    def __init__(self, *, connected: bool = True, accept: bool = True) -> None:
        self.connected = connected
        self.accept = accept
        self.calls: list[tuple[str, str, bool]] = []

    async def set_source_visible(
        self, *, scene: str, source: str, visible: bool
    ) -> dict[str, Any]:
        self.calls.append((scene, source, visible))
        if not self.accept:
            return {"ok": False, "error": "source_not_found"}
        return {"ok": True, "error": None}


def _pool() -> AudiencePool:
    return AudiencePool(clock=lambda: 0.0)


def _alerts(controller: FakeController, pool: AudiencePool | None = None) -> BroadcastAlerts:
    return BroadcastAlerts(pool or _pool(), controller, source="警报")


def _event(pool: AudiencePool, *, sender: str = "fan", at: float = 0.0, kind: str = "subscription"):
    pool.ingest(
        platform="twitch", room="s", sender=sender, text="订阅了", event=kind, now=at
    )


async def test_a_new_event_shows_the_alert_source() -> None:
    pool = _pool()
    controller = FakeController()
    alerts = _alerts(controller, pool)
    _event(pool, at=0.0)
    result = await alerts.step(now=1.0)
    assert result["ok"] is True
    assert result["reason"] == "fired"
    assert result["events"] == ["subscription"]
    assert controller.calls == [("", "警报", True)]


async def test_the_same_event_is_not_fired_twice() -> None:
    pool = _pool()
    controller = FakeController()
    alerts = _alerts(controller, pool)
    _event(pool, at=0.0)
    await alerts.step(now=1.0)
    again = await alerts.step(now=2.0)
    assert again["reason"] == "idle"
    assert len([call for call in controller.calls if call[2] is True]) == 1


async def test_a_stale_event_is_remembered_but_not_shown() -> None:
    pool = _pool()
    controller = FakeController()
    alerts = _alerts(controller, pool)
    _event(pool, at=0.0)
    result = await alerts.step(now=MAX_AGE_S + 30)
    assert result["reason"] == "idle"
    assert controller.calls == [], "启动时不该把历史事件全播一遍"
    assert alerts.counters["seen"] == 1


async def test_the_alert_hides_itself_when_due() -> None:
    pool = _pool()
    controller = FakeController()
    alerts = _alerts(controller, pool)
    _event(pool, at=0.0)
    await alerts.step(now=1.0)
    # 还没到收起的时刻。
    await alerts.step(now=1.0 + ALERT_VISIBLE_S - 1)
    assert [call[2] for call in controller.calls] == [True]
    # 到期之后收起。
    await alerts.step(now=1.0 + ALERT_VISIBLE_S + 1)
    assert [call[2] for call in controller.calls] == [True, False]
    assert alerts.counters["hidden"] == 1
    assert alerts.status()["visible_until"] is None


async def test_a_disconnected_controller_is_not_called() -> None:
    pool = _pool()
    controller = FakeController(connected=False)
    alerts = _alerts(controller, pool)
    _event(pool, at=0.0)
    result = await alerts.step(now=1.0)
    assert result["ok"] is False
    assert result["reason"] == "not_connected"
    assert controller.calls == []


async def test_a_refused_show_is_counted_and_not_retried_as_fresh() -> None:
    pool = _pool()
    controller = FakeController(accept=False)
    alerts = _alerts(controller, pool)
    _event(pool, at=0.0)
    result = await alerts.step(now=1.0)
    assert result["reason"] == "idle"
    assert alerts.counters["failed"] == 1
    # 事件已经记为已处理：不会每一拍都重试同一条。
    await alerts.step(now=2.0)
    assert alerts.counters["failed"] == 1


async def test_non_event_messages_never_fire() -> None:
    pool = _pool()
    controller = FakeController()
    alerts = _alerts(controller, pool)
    pool.ingest(platform="twitch", room="s", sender="a", text="这个怎么玩？", now=0.0)
    result = await alerts.step(now=1.0)
    assert result["reason"] == "idle"
    assert controller.calls == []


async def test_the_seen_table_is_bounded() -> None:
    pool = _pool()
    controller = FakeController(connected=False)
    alerts = _alerts(controller, pool)
    for index in range(SEEN_LIMIT + 20):
        _event(pool, sender=f"fan{index}", at=float(index))
        await alerts.step(now=float(index) + 1)
    assert len(alerts._seen) <= SEEN_LIMIT


def test_an_alert_needs_a_source_name() -> None:
    import pytest

    with pytest.raises(ValueError, match="needs a source name"):
        BroadcastAlerts(_pool(), FakeController(), source="   ")


def test_status_reports_the_source_and_counters() -> None:
    alerts = _alerts(FakeController())
    status = alerts.status()
    assert status["source"] == "警报"
    assert status["visible_until"] is None
    assert status["counters"]["fired"] == 0


async def test_a_real_clock_pool_fires_with_a_monotonic_now() -> None:
    """生产装配的时间轴：池用默认单调时钟，step 传 time.monotonic()。"""

    pool = AudiencePool()
    controller = FakeController()
    alerts = _alerts(controller, pool)
    pool.ingest(
        platform="twitch", room="s", sender="fan", text="订阅了", event="subscription"
    )
    result = await alerts.step(now=time.monotonic())
    assert result["reason"] == "fired"
    assert controller.calls == [("", "警报", True)]


async def test_a_wall_clock_now_sees_no_events_on_a_monotonic_pool() -> None:
    """两条时间轴混用的形状：纪元秒减单调秒远超窗口，每条事件都成了历史。

    这条用例钉住装配层必须传单调时刻的理由——它红的时候说明有人把墙钟
    传进了 step，而生产里的警报会因此永远不触发。
    """

    pool = AudiencePool()
    controller = FakeController()
    alerts = _alerts(controller, pool)
    pool.ingest(
        platform="twitch", room="s", sender="fan", text="订阅了", event="subscription"
    )
    result = await alerts.step(now=datetime.now(UTC).timestamp())
    assert result["reason"] == "idle"
    assert controller.calls == []
