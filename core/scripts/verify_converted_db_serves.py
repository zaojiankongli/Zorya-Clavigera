"""Does a CONVERTED database actually serve a real turn -- and survive a restart?

Round 58 verified "header is ciphertext + READY", a file-level fact. This drives the
real WS surface and reads the transcript back, then restarts on the same encrypted
file and does it again -- the second open is where a cipher mismatch or a stale WAL
would show.

Uses the contract the repo already proved (privacy_restore_drill.py):
  * boot with `--port 0` and SORA_PACING=off, read port+token from SORA_CORE_READY
  * auth is a bare frame {type: auth, payload: {token}}
  * correlate replies by `reply_to`, never by "the next message"
  * read the transcript with `core.snapshot`
An earlier attempt of mine timed out because it skipped the pacing flag and guessed
the ack type; this one copies the working pattern instead.
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import shutil
import subprocess
import sys
import uuid

REPO = pathlib.Path(__file__).resolve().parents[2]
ROOT = REPO / "core" / "dist" / "_convserve"
KEY = "converted-serve-key-0123456789"
MARK = "converted-db-turn-marker"


def header(p: pathlib.Path) -> str:
    if not p.exists():
        return "MISSING"
    return "PLAINTEXT" if p.read_bytes()[:16].startswith(b"SQLite format 3") else "ENCRYPTED"


async def _wait_ready(proc: subprocess.Popen, timeout_s: float = 180) -> tuple[int, str]:
    loop = asyncio.get_running_loop()
    buf = ""
    deadline = loop.time() + timeout_s
    while loop.time() < deadline:
        line = await asyncio.to_thread(proc.stdout.readline)
        if not line:
            break
        buf += line
        if "SORA_CORE_READY" in buf:
            port = int(buf.split("port=")[1].split()[0])
            token = buf.split("token=")[1].split()[0]
            return port, token
    raise RuntimeError(f"core never became ready:\n{buf[-2000:]}")


async def _call(ws, cmd: str, payload: dict | None = None) -> dict:
    mid = str(uuid.uuid4())
    await ws.send(
        json.dumps({"v": 1, "id": mid, "revision": 0, "type": cmd, "payload": payload or {}})
    )
    while True:
        frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=120))
        if frame.get("reply_to") == mid:
            return frame


async def _session(data_dir: pathlib.Path, env_extra: dict[str, str]):
    """Boot Core, run the callback, shut down. Returns the callback's value."""
    env = {**os.environ, "SORA_PACING": "off", **env_extra}
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.Popen(
        [sys.executable, "-m", "sora", "--data-dir", str(data_dir), "--port", "0"],
        cwd=str(REPO / "core"), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
    )
    import websockets

    try:
        port, token = await _wait_ready(proc)
        async with websockets.connect(f"ws://127.0.0.1:{port}/ws") as ws:
            await ws.send(json.dumps({"type": "auth", "payload": {"token": token}}))
            await ws.recv()
            return await _turn(ws)
    finally:
        proc.kill()
        await asyncio.to_thread(proc.communicate)
        await asyncio.sleep(0.6)


async def _turn(ws) -> dict:
    send = await _call(ws, "conversation.send", {"text": MARK, "offline": True})
    ok_send = send.get("type") != "error"
    snapshot = await _call(ws, "core.snapshot", {})
    messages = (snapshot.get("payload") or {}).get("messages") or []
    found = any(MARK in json.dumps(m) for m in messages)
    return {
        "send_ok": ok_send,
        "send_type": send.get("type"),
        "messages": len(messages),
        "marker_read_back": found,
    }


async def main() -> int:
    shutil.rmtree(ROOT, ignore_errors=True)
    data_dir = ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    sys.path.insert(0, str(REPO / "core" / "src"))
    from sora.config import resolve_paths

    paths = resolve_paths(data_dir=data_dir, cache_dir=ROOT / "cache")

    # 1. create plaintext
    await _session(data_dir, {})
    print(f"[1] created   : db={header(paths.db_path)}")

    # 2. convert
    paths.backups.mkdir(parents=True, exist_ok=True)
    (paths.backups / "pending-conversion.json").write_text(
        json.dumps({"staged_at": "x", "confirm_plaintext_expiry": True}), encoding="utf-8"
    )
    await _session(data_dir, {"SORA_DB_KEY": KEY})
    converted = header(paths.db_path)
    consumed = not (paths.backups / "pending-conversion.json").exists()
    print(f"[2] converted : db={converted} marker_consumed={consumed}")

    # 3. serve a turn against the converted db
    r3 = await _session(data_dir, {"SORA_DB_KEY": KEY})
    print(f"[3] turn on converted db : {r3}")

    # 4. restart on the same encrypted file, serve again
    r4 = await _session(data_dir, {"SORA_DB_KEY": KEY})
    print(f"[4] turn after restart   : {r4}")
    print(f"    db still {header(paths.db_path)}")

    ok = (
        converted == "ENCRYPTED"
        and consumed
        and r3.get("send_ok") and r3.get("marker_read_back")
        and r4.get("send_ok") and r4.get("marker_read_back")
    )
    print()
    print("CONVERTED_DB_SERVES_OK" if ok else "CONVERTED_DB_SERVE_FAILED")
    shutil.rmtree(ROOT, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
