"""Vault key derivation: cost, and whether it blocks the event loop.

The vault's create/unlock/lock methods are synchronous (scrypt with N=2**14). If
callers invoke them from async code, the KDF runs inline on the event loop thread and
every other task stalls for its duration. This measures both.
"""
from __future__ import annotations

import asyncio
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

from sora.scratch import pin_scratch_root_or_force

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


async def main() -> None:
    """Own the scratch directory, so the probe does not leak one per run.

    `pin_scratch_root()` only redirects when a base outside the worktree accepts
    file creation; an ad-hoc shell-launched child may have none, and then
    `mkdtemp` falls back to os.curdir. The try/finally removes the directory on
    either path -- measured 2026-10-18, this probe left `sora-vault-*` behind
    every time it ran.
    """
    pin_scratch_root_or_force()
    tmp = Path(tempfile.mkdtemp(prefix="sora-vault-"))
    try:
        await _measure(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


async def _measure(tmp: Path) -> None:
    from sora.continuity.vault import SCRYPT_N, Vault

    vault = Vault(tmp / "vault.json")
    print(f"scrypt N={SCRYPT_N} r=8 p=1")

    started = time.perf_counter()
    vault.create_privacy(password="correct horse battery staple")
    print(f"create_privacy: {(time.perf_counter() - started) * 1000:8.1f} ms")

    samples = []
    for _ in range(3):
        started = time.perf_counter()
        vault.unlock(password="correct horse battery staple")
        samples.append((time.perf_counter() - started) * 1000.0)
        vault.lock()
    unlock_ms = statistics.median(samples)
    print(f"unlock:         {unlock_ms:8.1f} ms  (n=3)")

    # Does it stall the loop? Run a 5 ms heartbeat alongside an unlock.
    ticks: list[float] = []
    stop = asyncio.Event()

    async def heartbeat() -> None:
        while not stop.is_set():
            ticks.append(time.perf_counter())
            await asyncio.sleep(0.005)

    hb = asyncio.create_task(heartbeat())
    await asyncio.sleep(0.05)
    ticks.clear()
    started = time.perf_counter()
    vault.unlock(password="correct horse battery staple")
    unlock_elapsed = (time.perf_counter() - started) * 1000.0
    stop.set()
    await hb

    # The tick count is the signal, not the gap: a fully blocked loop produces
    # zero ticks, so there is no pair of timestamps to difference. The first
    # version of this probe looked only at gaps and reported "loop kept running"
    # for a loop that had been blocked for the whole 67 ms.
    expected = unlock_elapsed / 5.0
    print()
    print(f"unlock took {unlock_elapsed:.1f} ms")
    print(f"heartbeat ticks during unlock: {len(ticks)} "
          f"(~{expected:.0f} if the loop stayed free)")
    blocked = len(ticks) < expected * 0.5
    print("=> loop BLOCKED for the duration" if blocked else "=> loop kept running")
    vault.lock()


asyncio.run(main())
