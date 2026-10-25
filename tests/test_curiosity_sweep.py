"""sweep 真的会被调用，但有节制（P-206）。

P-204 有生产者、P-205 有记忆，**但没有任何东西会调用它**：队列只在测试与浏览器里被填过。
这一片把「什么时候」补上，规则只有三条：
**有节制**（`MIN_INTERVAL_MINUTES`）、**永不致命**、**诚实地返回 0**。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sora.presence.curiosity_sweep import MIN_INTERVAL_MINUTES, CuriositySweepRunner


class _Clock:
    def __init__(self, now: datetime) -> None:
        self.current = now

    def now(self) -> datetime:
        return self.current


class _Producer:
    def __init__(self, *, adds: int = 1, boom: bool = False) -> None:
        self.calls = 0
        self._adds = adds
        self._boom = boom

    async def sweep(self):
        self.calls += 1
        if self._boom:
            raise RuntimeError("db hiccup")
        return [{"id": str(index)} for index in range(self._adds)]


NOW = datetime(2026, 10, 26, 9, 0, tzinfo=UTC)


async def test_the_first_sweep_runs() -> None:
    producer = _Producer(adds=2)
    runner = CuriositySweepRunner(producer, clock=_Clock(NOW))
    assert await runner.maybe_sweep() == 2
    assert producer.calls == 1


async def test_a_second_sweep_inside_the_window_does_nothing() -> None:
    producer = _Producer()
    clock = _Clock(NOW)
    runner = CuriositySweepRunner(producer, clock=clock)
    assert await runner.maybe_sweep() == 1
    clock.current = NOW + timedelta(minutes=MIN_INTERVAL_MINUTES - 1)
    assert await runner.maybe_sweep() == 0, "nobody changes in twenty-nine minutes"
    assert producer.calls == 1, "the producer must not even be asked"


async def test_the_sweep_runs_again_after_the_window() -> None:
    producer = _Producer(adds=1)
    clock = _Clock(NOW)
    runner = CuriositySweepRunner(producer, clock=clock)
    assert await runner.maybe_sweep() == 1
    clock.current = NOW + timedelta(minutes=MIN_INTERVAL_MINUTES)
    assert await runner.maybe_sweep() == 1
    assert producer.calls == 2


async def test_a_failing_sweep_never_raises_and_is_not_retried_every_tick() -> None:
    producer = _Producer(boom=True)
    clock = _Clock(NOW)
    runner = CuriositySweepRunner(producer, clock=clock)
    assert await runner.maybe_sweep() == 0, "a failure is not an exception to the heartbeat"
    clock.current = NOW + timedelta(minutes=1)
    assert await runner.maybe_sweep() == 0
    assert producer.calls == 1, (
        "the stamp is taken BEFORE the work: a broken sweep is not retried every tick"
    )


def test_the_heartbeat_calls_it() -> None:
    from pathlib import Path

    app = (Path(__file__).resolve().parents[1] / "core" / "src" / "sora" / "app.py").read_text(
        encoding="utf-8"
    )
    assert "curiosity_sweep.maybe_sweep(now)" in app, (
        "without this call the queue only fills from tests, never in the running product"
    )