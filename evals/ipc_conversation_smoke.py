from __future__ import annotations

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


async def main(text: str) -> int:
    host, port, token = read_endpoint()
    async with websockets.connect(f"ws://{host}:{port}/ws") as websocket:
        await websocket.send(
            json.dumps({"type": "auth", "payload": {"token": token}})
        )
        await websocket.recv()
        await websocket.send(
            json.dumps({"type": "conversation.send", "payload": {"text": text}})
        )
        chunks: list[str] = []
        while True:
            raw = await asyncio.wait_for(websocket.recv(), timeout=60)
            message = json.loads(raw)
            event_type = message.get("type", "")
            payload = message.get("payload") or {}
            if event_type == "conversation.delta":
                piece = payload.get("text") or ""
                if piece:
                    chunks.append(piece)
                if payload.get("done"):
                    break
            elif event_type == "conversation.error":
                print("error:", json.dumps(payload, ensure_ascii=False)[:300])
                break
        print("reply:", "".join(chunks)[:300])
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(asyncio.run(main(sys.argv[1])))
