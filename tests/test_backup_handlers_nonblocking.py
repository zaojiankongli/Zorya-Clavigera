"""Backup IPC handlers must not stall the event loop.

The backup functions are synchronous: SQLite backup API, SHA-256 over whole files,
tree copies. The handlers called them inline, which stalled the loop for the whole
operation - measured zero sampler ticks during backup.create, i.e. a full stall of
up to ~106 ms on an 8 MiB database and more as it grows. During that window no WS
read, streamed delta or background task could run.

The guard is loop lag with two controls, so the assertion cannot pass vacuously.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.config import resolve_paths
from sora.ipc import CoreContext
from sora.ipc.server import handle_command
from sora.protocol import Envelope
from sora.store import apply_migrations, create_engine, dispose_engine, health_probe
from sora.store.backup import (
    create_backup,
    list_backups,
    open_backup_read_only,
    verify_backup,
)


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
async def backup_ctx(tmp_path: Path):
    """A CoreContext with backup_fns wired the way app.py wires them."""
    paths = resolve_paths(data_dir=tmp_path / "data").ensure()
    engine = await create_engine(paths.db_path)
    await apply_migrations(engine)
    async with engine.begin() as conn:
        for i in range(4000):
            await conn.execute(
                text(
                    "INSERT INTO messages (id, conversation_id, role, content, created_at,"
                    " status, seq, memory_revision) VALUES (:id,'c','user',:c,:ts,"
                    "'complete',0,0)"
                ),
                {"id": f"m{i}", "c": "内容" * 30, "ts": "2026-09-22T00:00:00+00:00"},
            )

    async def health() -> bool:
        return await health_probe(engine)

    ctx = CoreContext(
        token="t",
        data_dir=str(paths.data),
        health_fn=health,
        backup_fns={
            "create": lambda: create_backup(paths),
            "list": lambda: list_backups(paths),
            "verify": lambda bid: verify_backup(paths, bid),
            "inspect": lambda bid: open_backup_read_only(paths, bid),
        },
        paths=paths,
    )
    yield ctx, paths
    await dispose_engine(engine)


async def test_controls_validate_the_sampler() -> None:
    """A free loop reports low lag; a synchronous burn is detected."""
    _elapsed, free_lag, free_samples = await measure_lag(lambda: asyncio.sleep(0.2))
    assert free_samples > 0 and free_lag < 50, (free_samples, free_lag)

    async def burn() -> None:
        end = time.perf_counter() + 0.2
        while time.perf_counter() < end:
            pass

    elapsed, burn_lag, burn_samples = await measure_lag(burn)
    # A fully blocked loop runs no sampler callbacks, so lag stays 0 and only the
    # sample count reveals the stall.
    assert burn_samples == 0 or burn_lag > 150, (burn_samples, burn_lag)
    assert elapsed > 150


@pytest.mark.parametrize("command", ["backup.list", "backup.create"])
async def test_backup_handlers_do_not_stall_the_loop(backup_ctx, command: str) -> None:
    ctx, _paths = backup_ctx
    env = Envelope(type=command, payload={})

    # Warm up so the measured call is not the first one.
    await handle_command(ctx, env)

    elapsed, lag_ms, samples = await measure_lag(lambda: handle_command(ctx, env))
    assert samples > 0, "the sampler never ran"
    # Inline this was a full stall (0 samples). The threshold is far above ordinary
    # jitter and far below the blocking behaviour.
    assert lag_ms < 100, (
        f"{command} stalled the loop for {lag_ms:.1f} ms (elapsed {elapsed:.1f} ms)"
    )


async def test_verify_and_inspect_handlers_do_not_stall_the_loop(backup_ctx) -> None:
    ctx, _paths = backup_ctx
    created = await handle_command(ctx, Envelope(type="backup.create", payload={}))
    backup_id = created.payload["backup"]["backup_id"]

    for command in ("backup.verify", "backup.inspect"):
        env = Envelope(type=command, payload={"backup_id": backup_id})
        await handle_command(ctx, env)
        elapsed, lag_ms, samples = await measure_lag(
            lambda env=env: handle_command(ctx, env)
        )
        assert samples > 0, f"{command}: sampler never ran"
        assert lag_ms < 100, (
            f"{command} stalled the loop for {lag_ms:.1f} ms (elapsed {elapsed:.1f} ms)"
        )


async def test_backup_handlers_still_return_the_expected_shape(backup_ctx) -> None:
    """Moving the calls to a thread must not change the payload."""
    ctx, _paths = backup_ctx
    created = await handle_command(ctx, Envelope(type="backup.create", payload={}))
    assert created.type == "backup.state"
    assert created.payload["backup"]["backup_id"]

    listed = await handle_command(ctx, Envelope(type="backup.list", payload={}))
    assert listed.type == "backup.state"
    assert len(listed.payload["backups"]) == 1

    backup_id = created.payload["backup"]["backup_id"]
    verified = await handle_command(
        ctx, Envelope(type="backup.verify", payload={"backup_id": backup_id})
    )
    assert verified.payload["verify"]["ok"] is True
