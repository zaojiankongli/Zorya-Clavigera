from __future__ import annotations

import asyncio
import json
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from sora.subproc import kill_tree

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "src"))

from sora.scratch import pin_scratch_root  # noqa: E402

PY = ROOT / "core" / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    PY = Path(sys.executable)


def main() -> int:
    pin_scratch_root(ROOT)
    tmp = Path(tempfile.mkdtemp(prefix="sora-accept-"))
    data = tmp / "data"
    stderr = tempfile.TemporaryFile(mode="w+t", encoding="utf-8")
    proc = subprocess.Popen(
        [str(PY), "-m", "sora", "--data-dir", str(data), "--host", "127.0.0.1", "--port", "0"],
        cwd=str(ROOT / "core"),
        stdout=subprocess.PIPE,
        stderr=stderr,
        text=True,
        encoding="utf-8",
    )
    try:
        assert proc.stdout is not None
        ready = proc.stdout.readline()
        m = re.search(r"token=(\S+).*host=(\S+).*port=(\d+)", ready)
        if not m:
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

    assert "--- Logging error ---" not in runtime_logs, "logging failed after READY"
    assert runtime_logs.count('"GET /health HTTP/1.1" 200') >= 3, "missing stderr access logs"
    assert token not in runtime_logs, "authentication token leaked into runtime logs"
    print("STDIO_ISOLATION_OK")
    print("ACCEPT_SMOKE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
