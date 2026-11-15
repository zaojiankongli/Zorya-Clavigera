# 真装一次应用并和它说话：READY / HEALTH / AUTH / BAD_AUTH / stdio 隔离。
#
# 运行: cd core && uv run python scripts/acceptance_smoke.py
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

from sora.subproc import kill_tree

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "src"))

from sora.scratch import (  # noqa: E402
    force_scratch_outside,
    pin_scratch_root,
    scratch_root_is_worktree,
)

PY = ROOT / "core" / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    PY = Path(sys.executable)

#: 等 Core 报 READY 的期限。不给期限时这道门有「永不返回」这种失败方式：
#: 2026-11-14 实测，临时根被钉到 %LOCALAPPDATA%\Sora\scratch 之后，
#: 该目录下建不出目录，Core 起不来也不报 READY，readline() 一直挂着，
#: 整道门既没有读数也没有错误。
READY_TIMEOUT_S = 120


def read_ready_line(proc: subprocess.Popen[str]) -> str:
    """读 Core 的第一行 READY；超过期限返回空串。"""

    lines: list[str] = []

    def reader() -> None:
        assert proc.stdout is not None
        lines.append(proc.stdout.readline())

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    thread.join(READY_TIMEOUT_S)
    if thread.is_alive():
        return ""
    return lines[0] if lines else ""


def argv_for(*, override: str, data: Path, py: Path) -> list[str]:
    """The command to smoke: a packaged executable, or the source tree.

    P-164: the same acceptance contract (hello, health.get over WS, the zero-provider
    set, a refused token, stdio isolation) can now run against the PACKAGED Core.
    Until this existed the packaged binary was only ever exercised by frozen_smoke
    (start + health + one auth), which is a smoke, not the acceptance contract.

    The override is ONE executable path, not a command line: shlex would eat the
    backslashes in a Windows path (measured), and there is nothing else a caller
    needs to vary. The run-specific data dir, host and ephemeral port are appended
    here for BOTH targets, so an override can never point two runs at one data
    directory. Unset keeps the source-tree behaviour byte-identical.
    """

    tail = ["--data-dir", str(data), "--host", "127.0.0.1", "--port", "0"]
    if override:
        return [override.strip('"')] + tail
    return [str(py), "-m", "sora"] + tail


def main() -> int:
    pin_scratch_root(ROOT)
    # P-201: try the no-probe redirect before giving up. On a machine whose profile
    # directory accepts creation this silences the warning below; here it returns None
    # and the old path (warn, then clean up) is what runs.
    force_scratch_outside(ROOT)
    if scratch_root_is_worktree(ROOT):
        # The pin gave up: no base outside the worktree accepts file creation
        # (measured: every candidate answers PermissionError for a sandboxed
        # child). Say so instead of leaking quietly -- this is what put a
        # `sora-accept-*` directory in `core/` on every run before the cleanup
        # below existed. Not fatal: the smoke test's job is to exercise the
        # binary, and the scratch root is the environment's problem.
        print(
            "WARNING scratch root is still inside the worktree; this run writes"
            " temporary data into the repository (the pin could not redirect)",
            file=sys.stderr,
        )
    tmp = Path(tempfile.mkdtemp(prefix="sora-accept-"))
    data = tmp / "data"
    stderr = tempfile.TemporaryFile(mode="w+t", encoding="utf-8")
    override = os.environ.get("SORA_ACCEPT_CMD", "").strip()
    argv = argv_for(override=override, data=data, py=PY)
    if override:
        print(f"ACCEPT_TARGET packaged={argv[0]}")
    proc = subprocess.Popen(
        argv,
        cwd=str(ROOT / "core"),
        stdout=subprocess.PIPE,
        stderr=stderr,
        text=True,
        encoding="utf-8",
    )
    try:
        assert proc.stdout is not None
        ready = read_ready_line(proc)
        m = re.search(r"token=(\S+).*host=(\S+).*port=(\d+)", ready)
        if not m:
            if not ready:
                print(
                    f"FAIL no READY within {READY_TIMEOUT_S}s; the core never started",
                    file=sys.stderr,
                )
                if stderr is not None:
                    stderr.seek(0)
                    print(stderr.read()[-2000:], file=sys.stderr)
            else:
                print("FAIL ready parse", file=sys.stderr)
            return 1
        token, host, port = m.group(1), m.group(2), int(m.group(3))
        print(f"READY host={host} port={port} token=[redacted]")
        # Match the shell dropping the handshake reader after READY.
        proc.stdout.close()
        url = f"http://{host}:{port}/health"
        for _ in range(3):
            with urllib.request.urlopen(url, timeout=5) as resp:
                body = resp.read().decode()
            assert json.loads(body).get("db_ok"), "database health failed"
        print("HEALTH", body)

        async def ws_check() -> None:
            import websockets

            async with websockets.connect(f"ws://{host}:{port}/ws") as ws:
                await ws.send(
                    json.dumps({"v": 1, "revision": 0, "type": "auth", "payload": {"token": token}})
                )
                ack = json.loads(await ws.recv())
                print("AUTH", ack.get("type"))
                assert ack.get("type") == "hello.ack"
                await ws.send(
                    json.dumps({"v": 1, "revision": 0, "type": "health.get", "payload": {}})
                )
                health = json.loads(await ws.recv())
                print("HEALTH_TYPE", health.get("type"))
                assert health.get("type") == "health.state"
                providers = health.get("payload", {}).get("providers", {})
                assert set(providers.values()) == {"disabled"}
            async with websockets.connect(f"ws://{host}:{port}/ws") as ws:
                await ws.send(
                    json.dumps(
                        {"v": 1, "revision": 0, "type": "auth", "payload": {"token": "wrong"}}
                    )
                )
                err = json.loads(await ws.recv())
                print("BAD_AUTH", err.get("type"), err.get("payload", {}).get("code"))
                assert err.get("payload", {}).get("code") == "unauthorized"

        asyncio.run(ws_check())
    finally:
        kill_tree(proc.pid)
        try:
            proc.wait(timeout=3)
        except Exception:
            pass
        stderr.seek(0)
        runtime_logs = stderr.read()
        stderr.close()
        # Remove this run's scratch directory. Without this the script left a
        # `sora-accept-<suffix>/` behind on EVERY run, and measured 2026-10-18 it
        # landed inside the repository: `pin_scratch_root` cannot redirect when no
        # candidate base outside the worktree accepts file creation, which is the
        # case for a sandboxed child on this machine -- every candidate (TEMP,
        # TMP, USERPROFILE, home, the drive root) answered PermissionError. The
        # pin is best-effort; the cleanup is not, so it is unconditional.
        # `ignore_errors` because a leaked directory must never turn a passing
        # smoke run into a failure; the worktree gate reports leftovers.
        shutil.rmtree(tmp, ignore_errors=True)

    assert "--- Logging error ---" not in runtime_logs, "logging failed after READY"
    assert runtime_logs.count('"GET /health HTTP/1.1" 200') >= 3, "missing stderr access logs"
    assert token not in runtime_logs, "authentication token leaked into runtime logs"
    print("STDIO_ISOLATION_OK")
    print("ACCEPT_SMOKE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
