"""Does a CONVERTED database actually serve a real turn -- under BOTH key sources?

Round 58 verified "header is ciphertext + READY", a file-level fact. This drives the
real WS surface and reads the transcript back, then restarts on the same encrypted
file and does it again -- the second open is where a cipher mismatch or a stale WAL
would show.

TWO CASES (2026-10-19, design U5)
---------------------------------
The design recorded that "the converted database really serves a turn" had only been
measured with an explicit `SORA_DB_KEY`; the **vault-derived key** path had no such
reading. Both are product paths, and they differ in where the key comes from at boot
(env vs. convenience-vault DPAPI unlock before the engine). This script runs both:

1. `env-key`: plaintext db, staged marker, conversion and serving under `SORA_DB_KEY`;
2. `vault-key`: a **convenience vault** (DPAPI), staged marker, conversion and serving
   with NO `SORA_DB_KEY` in the environment -- the key can only come from the vault
   unlocking itself at startup.

Both must convert, consume the marker, serve the offline turn, and serve it again
after a restart. Prints `CONVERTED_DB_SERVES_OK` only when both cases pass.

Boot contract (proved by `privacy_restore_drill.py`):
  * `--port 0` and `SORA_PACING=off`, read port+token from `SORA_CORE_READY`
  * auth is a bare frame `{type: auth, payload: {token}}`
  * correlate replies by `reply_to`, never by "the next message"
  * read the transcript with `core.snapshot`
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
PASSWORD = "correct horse battery staple"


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
    """Boot Core, run one turn, shut down. Returns the turn's result dict."""
    # Strip any ambient SORA_DB_KEY: the vault-key case must be unable to get a key
    # from the environment, otherwise the second case would silently repeat the first.
    env = {k: v for k, v in os.environ.items() if k != "SORA_DB_KEY"}
    env.update({"SORA_PACING": "off", **env_extra})
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    proc = subprocess.Popen(
        [sys.executable, "-m", "sora", "--data-dir", str(data_dir), "--port", "0"],
        cwd=str(REPO / "core"),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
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


async def _prepare_vault(paths) -> None:
    """A convenience vault + a completed onboarding, on a plaintext database."""
    from sora.application.onboarding import OnboardingService
    from sora.continuity.vault import Vault
    from sora.store import apply_migrations, create_engine, dispose_engine

    paths.root.mkdir(parents=True, exist_ok=True)
    paths.backups.mkdir(parents=True, exist_ok=True)
    engine = await create_engine(paths.db_path)
    try:
        await apply_migrations(engine)
        vault = Vault(paths.vault_path)
        onboarding = OnboardingService(engine=engine, paths=paths, vault=vault)
        await onboarding.ensure_schema()
        await onboarding.set_vault(mode="convenience", password=PASSWORD)
        await onboarding.set_nickname(nickname="convserve")
        await onboarding.ack_capabilities()
        await onboarding.complete()
    finally:
        await dispose_engine(engine)


async def run_case(name: str, use_vault: bool) -> bool:
    from sora.config import resolve_paths

    data_dir = ROOT / name / "data"
    shutil.rmtree(ROOT / name, ignore_errors=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    paths = resolve_paths(data_dir=data_dir, cache_dir=ROOT / name / "cache")
    if use_vault:
        await _prepare_vault(paths)

    print(f"[{name}] creating plaintext db (vault={use_vault})")
    await _session(data_dir, {})
    created = header(paths.db_path)

    paths.backups.mkdir(parents=True, exist_ok=True)
    (paths.backups / "pending-conversion.json").write_text(
        json.dumps({"staged_at": "x", "confirm_plaintext_expiry": True}), encoding="utf-8"
    )
    # env-key supplies SORA_DB_KEY; vault-key supplies NOTHING -- only the convenience
    # vault's startup_unlock (DPAPI) can make a key exist.
    convert_env = {} if use_vault else {"SORA_DB_KEY": KEY}
    await _session(data_dir, convert_env)
    converted = header(paths.db_path)
    consumed = not (paths.backups / "pending-conversion.json").exists()

    serve_env = {} if use_vault else {"SORA_DB_KEY": KEY}
    turn = await _session(data_dir, serve_env)
    turn2 = await _session(data_dir, serve_env)
    print(
        f"[{name}] created={created} converted={converted} marker_consumed={consumed} "
        f"turn={turn} turn_after_restart={turn2} db={header(paths.db_path)}"
    )
    ok = (
        created == "PLAINTEXT"
        and converted == "ENCRYPTED"
        and consumed
        and turn.get("send_ok")
        and turn.get("marker_read_back")
        and turn2.get("send_ok")
        and turn2.get("marker_read_back")
    )
    print(f"[{name}] {'PASS' if ok else 'FAIL'}")
    return ok


async def main() -> int:
    # P-378: this script spawns children, and on this machine
    # `tempfile.gettempdir()` resolves to `core/` (measured) -- the child inherits
    # TEMP/TMP, so the redirect has to happen before anything is created or spawned.
    # P-379: `or_force` also covers the case the probing pin cannot -- it returns None
    # when every candidate base refuses the probe write, and that used to be read here
    # as "proceed".
    from sora.scratch import pin_scratch_root_or_force

    pin_scratch_root_or_force()
    sys.path.insert(0, str(REPO / "core" / "src"))
    shutil.rmtree(ROOT, ignore_errors=True)
    ROOT.mkdir(parents=True, exist_ok=True)

    results = {
        "env-key": await run_case("env-key", use_vault=False),
        "vault-key": await run_case("vault-key", use_vault=True),
    }
    shutil.rmtree(ROOT, ignore_errors=True)
    ok = all(results.values())
    print()
    print("cases:", json.dumps(results))
    print("CONVERTED_DB_SERVES_OK" if ok else "CONVERTED_DB_SERVE_FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
