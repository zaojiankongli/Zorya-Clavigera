"""Does the frozen Core actually start and serve, not merely build?

The PyInstaller build was deferred for the whole pass. Round 37 showed what deferring a
build check costs: the shell had been uncompilable for 36 rounds. Building is not the
same as running, so this launches the frozen executable the way the shell does, waits
for SORA_CORE_READY, and exercises /health and the authenticated WS handshake.

It skips (with a clear message) when the exe is absent, so it does not report a false
failure on a machine that has not frozen yet.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import quote

from sora.ports.status import resolve_provider_status
from sora.scratch import pin_scratch_root_or_force
from sora.subproc import kill_tree

ROOT = Path(__file__).resolve().parents[2]
EXE = ROOT / "core" / "dist" / "sora-core" / "sora-core.exe"
# PyInstaller's onedir layout puts the interpreter and every collected library
# beside the exe. The exe alone cannot run: it loads `_internal/python312.dll`
# at startup and dies before printing anything.
INTERNAL = EXE.parent / "_internal"


def _newest_source_mtime() -> float:
    """The newest mtime among the files this exe is supposed to contain.

    Only ``core/src/sora`` -- the packaged application code. Deliberately not
    the test tree, the docs, or the shell: those change constantly and are not
    in the artifact, so counting them would report "stale" on every run and
    train everyone to ignore the answer.
    """
    newest = 0.0
    for path in (ROOT / "core" / "src" / "sora").rglob("*.py"):
        try:
            newest = max(newest, path.stat().st_mtime)
        except OSError:
            continue
    return newest


def _report_staleness() -> bool:
    """Is the frozen exe older than the source it packages?

    Printed, never fatal. A stale build is a *local* condition -- the artifact is
    gitignored and the shell falls back to source when it is absent -- so
    failing here would redden every developer who has not re-frozen. But silence
    is how a 14-round-old freeze went unnoticed: this gate had never been run,
    so nobody learned the exe was from two days earlier.

    The check exists because nothing else can notice. `build_core_exe.ps1` is
    manual, no CI builds it, and the pre-push hook runs `perf_all --quick`,
    which SKIPS every long_running member -- frozen-smoke among them (verified:
    `--quick --component distribution` reports PERF_ALL_NOTHING_RAN). So a
    stale freeze is invisible to every automated path that exists.

    Returns True when stale.
    """
    newest = _newest_source_mtime()
    if newest <= 0:
        return False
    exe_mtime = EXE.stat().st_mtime
    if exe_mtime >= newest:
        print("frozen exe is at least as new as core/src/sora")
        return False
    hours = (newest - exe_mtime) / 3600.0
    print(
        f"WARNING frozen exe is older than core/src/sora by {hours:.1f}h "
        "-- it does not contain the current source. Rebuild before trusting"
        " any packaged-Core behaviour (this run still verifies the OLD build)."
    )
    print("FROZEN_SMOKE_STALE")
    return True


def main() -> int:
    pin_scratch_root_or_force()

    # `--staleness-only`: report whether the artifact contains the current
    # source, WITHOUT starting it. Fast (one directory walk), so a quick gate can
    # run it; the full smoke below takes long enough that it is a long_running
    # member and `--quick` skips it, which is how a two-day-old freeze went
    # unnoticed for 14 rounds.
    #
    # Exits 0 in BOTH cases on purpose. Staleness is a local condition -- the
    # artifact is gitignored and the shell falls back to source -- so a non-zero
    # exit here would redden every developer who has not re-frozen, and they
    # would learn to ignore it. The marker line is the signal; `FROZEN_STALE`
    # versus `FROZEN_CURRENT` is greppable, and a wrapper that *wants* to be
    # strict can act on it.
    if "--staleness-only" in sys.argv[1:]:
        if not EXE.exists():
            print(f"frozen exe not found: {EXE}")
            print("FROZEN_ABSENT")
            return 0
        if not INTERNAL.is_dir():
            print(f"frozen exe exists but {INTERNAL.name}/ is missing: {EXE.parent}")
            print("FROZEN_INCOMPLETE")
            return 0
        _report_staleness()
        return 0

    if not EXE.exists():
        print(f"frozen exe not found: {EXE}")
        print("run `powershell -File scripts/build_core_exe.ps1` in core/ first")
        print("FROZEN_SMOKE_SKIPPED")
        return 0
    if not INTERNAL.is_dir():
        # A *partial* build, not a missing one. `EXE.exists()` is not "there is a
        # frozen Core here": an onedir build whose `_internal/` tree is absent
        # (interrupted build, interrupted cleanup, a copy that dropped hidden
        # dirs) is a 12 MB launcher with no interpreter. Running it yields an
        # empty stdout, and the gate then reported "could not parse READY line:
        # ''" -- which reads like a Core defect when the real answer is "this
        # artifact is not a build". Name the actual condition instead.
        print(f"frozen exe exists but {INTERNAL.name}/ is missing: {EXE.parent}")
        print("this is a partial build, not a missing one -- rebuild with")
        print("`powershell -File scripts/build_core_exe.ps1` in core/")
        print("FROZEN_SMOKE_INCOMPLETE")
        return 1
    stale = _report_staleness()

    tmp = Path(tempfile.mkdtemp(prefix="sora-frozen-"))
    data = tmp / "data"
    stderr = tempfile.TemporaryFile(mode="w+t", encoding="utf-8")
    proc = subprocess.Popen(
        [str(EXE), "--data-dir", str(data), "--host", "127.0.0.1", "--port", "0"],
        cwd=str(EXE.parent),
        stdout=subprocess.PIPE,
        stderr=stderr,
        text=True,
        encoding="utf-8",
    )
    token = ""
    try:
        assert proc.stdout is not None
        ready = proc.stdout.readline()
        match = re.search(r"token=(\S+).*host=(\S+).*port=(\d+)", ready)
        if not match:
            print(f"FAIL could not parse READY line: {ready!r}")
            print("FROZEN_SMOKE_FAILED")
            return 1
        token, host, port = match.group(1), match.group(2), int(match.group(3))
        print(f"READY host={host} port={port} token=[redacted]")

        body = ""
        for _ in range(3):
            with urllib.request.urlopen(f"http://{host}:{port}/health", timeout=10) as resp:
                body = resp.read().decode()
        health = json.loads(body)
        assert health.get("db_ok") is True, health
        print("HEALTH db_ok=" + str(health.get("db_ok")))
        # The child boots against an isolated data root, so the expectation has to be
        # computed under that same root. `--data-dir tmp/data` publishes
        # SORA_DATA_ROOT=tmp inside the child, and the provider-config channel
        # (provider-env file and its DPAPI-protected secrets) follows that root.
        # Comparing against the *parent's* machine-level status was only ever equal
        # because the isolation was broken: the gate had encoded the defect as the
        # expected value, and it started failing the moment the child stopped
        # reading the user's real config.
        previous_root = os.environ.get("SORA_DATA_ROOT")
        os.environ["SORA_DATA_ROOT"] = str(tmp.resolve())
        try:
            expected_providers = resolve_provider_status()
        finally:
            if previous_root is None:
                os.environ.pop("SORA_DATA_ROOT", None)
            else:
                os.environ["SORA_DATA_ROOT"] = previous_root
        assert health["providers"] == expected_providers, {
            "expected": expected_providers,
            "actual": health["providers"],
        }

        async def ws_check() -> None:
            import websockets

            async with websockets.connect(f"ws://{host}:{port}/ws") as ws:
                await ws.send(
                    json.dumps(
                        {"v": 1, "revision": 0, "type": "auth", "payload": {"token": token}}
                    )
                )
                ack = json.loads(await ws.recv())
                assert ack.get("type") == "hello.ack", ack
                print("AUTH " + str(ack.get("type")))

        asyncio.run(ws_check())
    finally:
        kill_tree(proc.pid)
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
        stderr.seek(0)
        logs = stderr.read()
        stderr.close()
        shutil.rmtree(tmp, ignore_errors=True)

    encoded = base64.urlsafe_b64encode(token.encode("utf-8")).decode("ascii") if token else ""
    token_fragments = {token, quote(token, safe=""), encoded}
    token_fragments.update(
        token[start:end]
        for start in range(len(token))
        for end in range(start + 8, len(token) + 1)
    )
    if any(fragment and fragment in logs for fragment in token_fragments):
        print("FAIL token-derived content leaked into the frozen process logs")
        print("FROZEN_SMOKE_FAILED")
        return 1
    print("no token in runtime logs")
    if stale:
        # Still OK: this run proved the *old* artifact starts and serves, which
        # is a real property of a real build. The marker is what a reader must
        # not miss, because "the frozen smoke passed" would otherwise be read as
        # "the current code freezes and runs".
        print("FROZEN_SMOKE_OK (stale: this verified a build older than the source)")
    else:
        print("FROZEN_SMOKE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())