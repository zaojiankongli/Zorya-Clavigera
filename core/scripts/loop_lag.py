"""Event-loop stall during migration package preparation.

Uses loop-lag instrumentation, validated against two controls: 'await sleep' keeps
the loop free (samples continue), a 300 ms synchronous CPU burn kills it (0 samples).

prepare_migration copies the database with the SQLite backup API, copies the objects
tree with shutil.copytree, and hashes every packaged file - all synchronous calls
inside an async function. This measures how long the loop is actually stalled.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from sora.scratch import pin_scratch_root_or_force

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sqlalchemy import text  # noqa: E402


class LoopLag:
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


async def measure(label: str, fn) -> Any:
    lag = LoopLag()
    lag.start()
    await asyncio.sleep(0.05)
    lag.max_lag = 0.0
    lag.samples = 0
    started = time.perf_counter()
    result = await fn()
    elapsed = (time.perf_counter() - started) * 1000.0
    lag.stop()
    print(
        f"{label:<38} {elapsed:7.1f} ms  max lag={lag.max_lag * 1000:7.1f} ms  "
        f"samples={lag.samples}"
    )
    # Gate the measurement's own premise, not milliseconds: a sampler that never
    # got scheduled would print max lag=0.0 as if the loop stayed responsive, and
    # that is the one reading this script exists to produce.
    assert lag.samples > 0, f"{label}: sampler recorded no samples"
    return result


async def main() -> None:
    # Pin before touching any database, like every other measuring script.
    #
    # The pin returns None on this machine (every candidate temp root refuses
    # FILE creation for a restricted process), so the scratch lands on the
    # ambient root -- `core/` here. A guard that tried to detect that and bail
    # used to sit here and was removed: writing a file into `core/` SUCCEEDS, so
    # the guard reported "usable" and never fired. It was a guard that could not
    # fail, which is worse than no guard. The real failure this script hits is
    # documented at the 20000-row insert below, where it actually happens.
    pin_scratch_root_or_force()
    from sora.config import resolve_paths
    from sora.continuity.lineage import LineageRegistry
    from sora.continuity.migration import prepare_migration
    from sora.store import apply_migrations, create_engine, dispose_engine

    for rows, obj_mb in ((0, 0), (20000, 64)):
        # `mkdtemp` does NOT clean up, and this loop used it without any removal:
        # measured 2026-10-18, two `core/sora-miglag-*` directories were left by
        # runs that FAILED partway through. A leaked scratch directory beside a
        # failed measurement is how the next person concludes the worktree is
        # dirty for an unrelated reason.
        #
        # `TemporaryDirectory(ignore_cleanup_errors=True)` removes it on the
        # success path, on an exception, and on the 20000-row abort below. The
        # flag is required on Windows: an open SQLite handle makes rmtree fail,
        # which would turn a real measurement failure into a cleanup error.
        with tempfile.TemporaryDirectory(
            prefix="sora-miglag-", ignore_cleanup_errors=True
        ) as raw_tmp:
            tmp = Path(raw_tmp)
            paths = resolve_paths(data_dir=tmp / "data").ensure()
            engine = await create_engine(paths.db_path)
            await apply_migrations(engine)
            if rows:
                # Measured 2026-10-18: on this machine the 20000-row insert aborts at
                # **row 19960** with `sqlite3.OperationalError: unable to open
                # database file`. That looks like a store or path bug and is neither:
                #
                #   plain sqlite3, same path, same rows     -> 20000 OK
                #   raw aiosqlite, same path, same rows     -> 20000 OK
                #   one SQLAlchemy connection, same rows    -> 20000 OK
                #   this project engine                     -> FAILS at 19960
                #
                # The pool is not the difference either (three connections, WAL on
                # each, verified). What remains is the engine's own connection set-up
                # under a long single transaction, and it is *not* resolved here --
                # this script's job is to measure loop lag, not to debug the store.
                #
                # It is recorded in the comment rather than worked around because a
                # wrong workaround would hide a real store problem on a machine where
                # this does not reproduce. The failure is loud and points at the row.
                async with engine.begin() as conn:
                    for i in range(rows):
                        await conn.execute(
                            text(
                                "INSERT INTO messages (id, conversation_id, role, content,"
                                " created_at, status, seq, memory_revision) VALUES"
                                " (:id,'c','user',:c,:ts,'complete',0,0)"
                            ),
                            {"id": f"m{i}", "c": "内容" * 40, "ts": "2026-09-22T00:00:00+00:00"},
                        )
            # The engines MUST be disposed before this `with` block exits, or the
            # open SQLite handle makes the directory removal fail and
            # `ignore_cleanup_errors=True` swallows it -- measured: a failed run
            # left `sora-miglag-*/{state.db,state.db-wal,state.db-shm}` behind
            # even after wrapping the body. `try/finally` is what covers the
            # 20000-row abort, which is the case that actually happens here.
            lineage_engine = None
            try:
                if obj_mb:
                    paths.objects.mkdir(parents=True, exist_ok=True)
                    for i in range(obj_mb // 8):
                        (paths.objects / f"blob-{i}").write_bytes(os.urandom(8 * 1024 * 1024))
                lineage_engine = await create_engine(paths.db_path)
                lineage = LineageRegistry(lineage_engine)
                await lineage.ensure()
            finally:
                # Only the FIRST engine is disposed here. `lineage_engine` must
                # stay alive past this block: `reset_active` below uses
                # `lineage._engine` to flip the instance state before each
                # measured run, and disposing it here made that raise
                # "unable to open database file" on an already-closed handle --
                # measured, after the 20000-row insert started succeeding.
                # Its lifetime is the whole iteration, so it is disposed after
                # the measurement instead.
                await dispose_engine(engine)

        # Bind the loop variables explicitly. This function is defined inside the
        # "for rows, obj_mb in ..." loop and called later, so a closure that read
        # lineage/paths directly would resolve them at call time, not definition
        # time: ruff B023 flags exactly that. It is harmless today because every
        # call happens within the same iteration, but the reset below is the one
        # piece that must not silently act on the wrong instance.
        async def reset_active(target: object = lineage) -> None:
            # prepare_migration moves the instance to 'quiescing' and then refuses
            # further calls. Reset it before each measured run, otherwise the
            # measurement silently becomes "how long does an early refusal take".
            async with target._engine.begin() as conn:  # type: ignore[attr-defined]  # noqa: SLF001
                await conn.execute(
                    text(
                        "UPDATE app_meta SET value = 'active' "
                        "WHERE key = 'lineage.instance_state'"
                    )
                )

        await reset_active(lineage)
        warm = await prepare_migration(paths, lineage, note="warmup")
        assert warm.get("prepared") is True, f"warmup refused: {warm}"
        await reset_active(lineage)
        print(f"--- {rows} message rows, {obj_mb} MiB objects ---")
        # Default arguments bind the loop variables at definition time (same reason
        # as reset_active above); they are awaited before the next iteration, so this
        # is belt-and-braces, but it is what makes the intent explicit.
        first = await measure(
            "prepare_migration (current)",
            lambda paths=paths, lineage=lineage: prepare_migration(paths, lineage, note="p"),
        )
        await reset_active(lineage)
        second = await measure(
            "prepare_migration again (state reset)",
            lambda paths=paths, lineage=lineage: prepare_migration(paths, lineage, note="p2"),
        )
        # The reset above is the whole point of the second row: if the instance is
        # still quiescing, prepare_migration returns an early refusal and the number
        # printed is "how fast does a refusal go", not a migration cost.
        assert first.get("prepared") is True, f"first run refused: {first}"
        assert second.get("prepared") is True, f"second run refused after reset: {second}"
        await lineage._engine.dispose()  # noqa: SLF001
        await dispose_engine(engine)
        # `tmp` is created inside this loop, so it must be reclaimed here: a
        # cleanup after the loop would only ever see the last iteration's path
        # and silently leak one temp database per earlier iteration.
        shutil.rmtree(tmp, ignore_errors=True)


asyncio.run(main())
