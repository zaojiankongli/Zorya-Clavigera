from __future__ import annotations

import argparse
import asyncio
import json
import re
from pathlib import Path

import websockets

LOG = Path("C:/Users/Public/onebot-core6.log")


def read_endpoint() -> tuple[str, int, str]:
    for line in LOG.read_text(encoding="utf-16", errors="ignore").splitlines():
        if "SORA_CORE_READY" not in line:
            continue
        token = re.search(r"token=(\S+)", line)
        host = re.search(r"host=(\S+)", line)
        port = re.search(r"port=(\d+)", line)
        if token and host and port:
            return host.group(1), int(port.group(1)), token.group(1)
    raise RuntimeError("SORA_CORE_READY not found")


async def main(source: Path) -> int:
    records = json.loads(source.read_text(encoding="utf-8"))
    host, port, token = read_endpoint()
    async with websockets.connect(f"ws://{host}:{port}/ws") as websocket:
        await websocket.send(
            json.dumps({"type": "auth", "payload": {"token": token}})
        )
        await websocket.recv()
        await websocket.send(
            json.dumps(
                {
                    "type": "memory.import",
                    "payload": {"records": records},
                }
            )
        )
        reply = await websocket.recv()
        print("import:", reply[:400])
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.source)))
