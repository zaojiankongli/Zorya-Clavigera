# R3b 的门禁：高频循环只决定「什么时候去问一次」。
#
# 三条不变量：回合在跑就不问；刚说过就在间隔内不问；问到了就记账。
# 内容与抑制链不在这里——它们仍然只有 speaker 一份。

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from sora.application.cadence import CadencePolicy
from sora.application.pulse import PresencePulse


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self.now_value = now

    def now(self) -> datetime:
        return self.now_value

    def advance(self, seconds: float) -> None:
        self.now_value = self.now_value + timedelta(seconds=seconds)


class FakeRuns:
    def __init__(self) -> None:
        self.busy = False
        self.asks = 0

    def has_active_run(self) -> bool:
        return self.busy


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(datetime(2026, 11, 12, 9, 0, tzinfo=UTC))


@pytest.fixture
def policy() -> CadencePolicy:
    return CadencePolicy(
        name="test",
        daily_cap=2,
        cooldown_min=1,
        poll_interval_s=0.05,
        min_gap_s=10.0,
    )


@pytest.mark.asyncio
async def test_a_turn_in_flight_never_asks(policy, clock) -> None:
    runs = FakeRuns()
    runs.busy = True
    asked: list[int] = []

    async def on_ready() -> dict | None:
        asked.append(1)
        return {"initiative_id": "x"}

    pulse = PresencePulse(runs=runs, on_ready=on_ready, policy=policy, clock=clock)
    assert await pulse.tick_once() == "run_in_flight"
    assert asked == []
    assert pulse.state.skipped_busy == 1


@pytest.mark.asyncio
async def test_the_gap_is_measured_from_the_last_spoken_line(policy, clock) -> None:
    runs = FakeRuns()

    async def on_ready() -> dict | None:
        return {"initiative_id": "x"}

    pulse = PresencePulse(runs=runs, on_ready=on_ready, policy=policy, clock=clock)
    assert await pulse.tick_once() == "spoke"
    assert pulse.state.fired == 1

    clock.advance(4.0)
    assert await pulse.tick_once() == "too_soon"
    assert pulse.state.skipped_gap == 1

    clock.advance(7.0)  # 11 s total, past the 10 s gap
    assert await pulse.tick_once() == "spoke"
    assert pulse.state.fired == 2


@pytest.mark.asyncio
async def test_a_quiet_verdict_does_not_start_the_gap(policy, clock) -> None:
    runs = FakeRuns()

    async def on_ready() -> dict | None:
        return None

    pulse = PresencePulse(runs=runs, on_ready=on_ready, policy=policy, clock=clock)
    assert await pulse.tick_once() == "quiet"
    assert pulse.state.last_fired_at is None
    assert await pulse.tick_once() == "quiet"
    assert pulse.state.fired == 0


@pytest.mark.asyncio
async def test_the_pulse_uses_the_policy_it_was_built_with(clock) -> None:
    fast = CadencePolicy(
        name="fast", daily_cap=2, cooldown_min=1, poll_interval_s=0.05, min_gap_s=1.0
    )
    runs = FakeRuns()

    async def on_ready() -> dict | None:
        return {"initiative_id": "x"}

    pulse = PresencePulse(runs=runs, on_ready=on_ready, policy=fast, clock=clock)
    await pulse.tick_once()
    clock.advance(1.5)
    assert await pulse.tick_once() == "spoke"
