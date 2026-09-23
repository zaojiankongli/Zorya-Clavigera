"""Blocking work in migration preparation must not stall the event loop.

prepare_migration copies the database with the SQLite backup API, copies the objects
tree, and hashes every packaged file. Run inline these stalled the event loop for the
whole duration - measured max loop lag 437 ms on a 64 MiB objects tree, during which
no WS read, streamed delta or background task could run. The work now runs in a
worker thread.

The guard is loop lag (how late a scheduled timer fires), not elapsed time, so it is
machine-independent in the same way a query plan is: a blocked loop produces a lag
close to the duration of the blocking call, a free loop produces a few milliseconds.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.config import resolve_paths
from sora.continuity.lineage import LineageRegistry
from sora.continuity.migration import prepare_migration
from sora.store import apply_migrations, create_engine, dispose_engine


class LoopLag:
    """Samples how late a 10 ms timer actually fires."""

    def __init__(self, interval: float = 0.010) -> None:
        self.interval = interval
        self.max_lag = 0.0
        self.samples = 0
        self._handle: asyncio.TimerHandle | None = None
        self._stop = False

    def _tick(self) -> None:
        self.max_lag = max(self.max_lag, time.perf_counter() - self._expected)
        self.samples += 1
        if not self._stop:
            self._schedule()

    def _schedule(self) -> None:
        self._expected = time.perf_counter() + self.interval
        self._handle = asyncio.get_running_loop().call_later(self.interval, self._tick)

    def start(self) -> None:
        self._stop = False
        self._schedule()

    def stop(self) -> None:
        self._stop = True
        if self._handle is not None:
            self._handle.cancel()


async def measure_lag(fn: Callable[[], Awaitable[object]]) -> tuple[float, float, int]:
    lag = LoopLag()
    lag.start()
    await asyncio.sleep(0.05)
    lag.max_lag = 0.0
    lag.samples = 0
    started = time.perf_counter()
    await fn()
    elapsed = (time.perf_counter() - started) * 1000.0
    lag.stop()
    return elapsed, lag.max_lag * 1000.0, lag.samples


@pytest_asyncio.fixture
async def lineage(tmp_path: Path):
    paths = resolve_paths(data_dir=tmp_path / "data").ensure()
    engine = await create_engine(paths.db_path)
    await apply_migrations(engine)
    await dispose_engine(engine)
    reg = LineageRegistry(await create_engine(paths.db_path))
    await reg.ensure()
    yield paths, reg
    await reg._engine.dispose()  # noqa: SLF001


async def _reset_active(reg: LineageRegistry) -> None:
    """prepare_migration moves the instance to 'quiescing' and then refuses."""
    async with reg._engine.begin() as conn:  # noqa: SLF001
        await conn.execute(
            text(
                "UPDATE app_meta SET value = 'active' "
                "WHERE key = 'lineage.instance_state'"
            )
        )


async def test_control_a_free_loop_reports_low_lag() -> None:
    """Sanity: awaiting a sleep must not register as a stall."""
    _elapsed, lag_ms, samples = await measure_lag(lambda: asyncio.sleep(0.2))
    assert samples > 0, "the sampler did not run at all"
    assert lag_ms < 50, f"a free loop reported {lag_ms:.1f} ms of lag"


async def test_control_a_synchronous_burn_is_detected() -> None:
    """Sanity: a 200 ms synchronous burn must register as a stall.

    Without this control the assertion below could pass vacuously.
    """

    async def burn() -> None:
        end = time.perf_counter() + 0.2
        while time.perf_counter() < end:
            pass

    elapsed, lag_ms, samples = await measure_lag(burn)
    # A fully blocked loop runs no sampler callbacks at all, so max_lag stays 0 and
    # only the sample count reveals the stall. Asserting on lag alone would make
    # this control silently vacuous - which is exactly what happened first time.
    assert samples == 0 or lag_ms > 150, (
        f"a 200 ms burn reported samples={samples} lag={lag_ms:.1f} ms; "
        f"the sampler is not detecting stalls"
    )
    assert elapsed > 150


async def test_prepare_migration_does_not_stall_the_loop(lineage) -> None:
    """The whole packaging path must keep the loop responsive."""
    paths, reg = lineage
    # A real objects tree, so the copytree and hashing work is actually exercised.
    paths.objects.mkdir(parents=True, exist_ok=True)
    for i in range(8):
        (paths.objects / f"blob-{i}").write_bytes(os.urandom(4 * 1024 * 1024))

    await _reset_active(reg)
    warm = await prepare_migration(paths, reg, note="warmup")
    assert warm.get("prepared") is True, warm
    await _reset_active(reg)

    elapsed, lag_ms, samples = await measure_lag(
        lambda: prepare_migration(paths, reg, note="measured")
    )
    assert samples > 0
    # The blocking version measured ~437 ms of lag here; the threshold is set well
    # below that but far above ordinary scheduling jitter.
    assert lag_ms < 100, (
        f"prepare_migration stalled the loop for {lag_ms:.1f} ms "
        f"(elapsed {elapsed:.1f} ms)"
    )


@pytest.mark.parametrize("expected_key", ["manifest", "package_dir"])
async def test_prepare_migration_still_returns_a_package(lineage, expected_key: str) -> None:
    """Moving work to a thread must not change what is produced."""
    paths, reg = lineage
    await _reset_active(reg)
    result = await prepare_migration(paths, reg, note="shape")
    assert result.get("prepared") is True, result
    assert expected_key in result, sorted(result)
