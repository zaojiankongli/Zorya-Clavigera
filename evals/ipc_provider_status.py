from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import websockets

LOG = Path("C:/Users/Public/onebot-core6.log")


def read_endpoint() -> tuple[str, int, str]:
    lines = LOG.read_text(encoding="utf-16", errors="ignore").splitlines()
    for line in reversed(lines):
        if "SORA_CORE_READY" not in line:
            continue
        token = re.search(r"token=(\S+)", line)
        host = re.search(r"host=(\S+)", line)
        port = re.search(r"port=(\d+)", line)
        if token and host and port:
            return host.group(1), int(port.group(1)), token.group(1)
    raise RuntimeError("SORA_CORE_READY not found")


async def main() -> int:
    host, port, token = read_endpoint()
    async with websockets.connect(f"ws://{host}:{port}/ws") as websocket:
        await websocket.send(
            json.dumps({"type": "auth", "payload": {"token": token}})
        )
        auth_reply = await websocket.recv()
        print("auth:", auth_reply[:160])
        await websocket.send(
            json.dumps({"type": "memory.provider_status", "payload": {}})
        )
        status_reply = await websocket.recv()
        print("status:", status_reply[:600])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
