from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = ROOT / "core" / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    PY = Path(sys.executable)


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="sora-accept-"))
    data = tmp / "data"
    env = os.environ.copy()
    proc = subprocess.Popen(
        [str(PY), "-m", "sora", "--data-dir", str(data), "--host", "127.0.0.1", "--port", "0"],
        cwd=str(ROOT / "core"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        assert proc.stdout is not None
        ready = proc.stdout.readline()
        print("READY", ready.strip())
        m = re.search(r"token=(\S+).*host=(\S+).*port=(\d+)", ready)
        if not m:
            print("FAIL ready parse", file=sys.stderr)
            return 1
        token, host, port = m.group(1), m.group(2), int(m.group(3))
        url = f"http://{host}:{port}/health"
        with urllib.request.urlopen(url, timeout=5) as resp:
            body = resp.read().decode()
        print("HEALTH", body)
        if '"db_ok":true' not in body.replace(" ", ""):
            # allow spacing
            health = json.loads(body)
            if not health.get("db_ok"):
                print("FAIL health", file=sys.stderr)
                return 1

        async def ws_check() -> None:
            import websockets

            async with websockets.connect(f"ws://{host}:{port}/ws") as ws:
                await ws.send(
                    json.dumps(
                        {"v": 1, "revision": 0, "type": "auth", "payload": {"token": token}}
                    )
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
        print("ACCEPT_SMOKE_OK")
        return 0
    finally:
        proc.kill()
        try:
            proc.wait(timeout=3)
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
