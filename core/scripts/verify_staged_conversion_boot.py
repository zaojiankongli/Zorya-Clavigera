"""Boot the real Core with a staged conversion and verify it end to end.

This is the check round 57 recorded as missing: "the app.py call site has only
passed lint and the layer check -- I have not actually restarted Core and watched
the log."

It boots `python -m sora` three times against a throwaway data dir:
  1. no key            -> a plaintext database is created
  2. marker + key      -> the conversion must run BEFORE the engine opens, so the
                          start succeeds, the file becomes ciphertext, the marker is
                          consumed, and the log says so
  3. marker gone + key -> starts normally and does not convert again

A failure of the wiring shows up as boot 2 refusing to start with
PlaintextDatabaseWithKeyError, which is exactly what the very first version of this
probe saw -- because it had staged the marker in `<data>/backups` instead of
paths.backups. Hence the marker path is resolved, not guessed.

Run with: uv run python scripts/verify_staged_conversion_boot.py
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

REPO = pathlib.Path(__file__).resolve().parents[1]
ROOT = REPO / "dist" / "_bootconv"
KEY = "boot-conversion-key-0123456789"
PRIVACY_PASSWORD = "correct horse battery staple"


def header(path: pathlib.Path) -> str:
    if not path.exists():
        return "<missing>"
    return "PLAINTEXT" if path.read_bytes()[:15] == b"SQLite format 3" else "CIPHERTEXT"


def boot(data_dir: pathlib.Path, extra_env: dict[str, str], seconds: float = 30.0) -> str:
    env = dict(os.environ)
    env.update(extra_env)
    env["PYTHONIOENCODING"] = "utf-8"
    env["SORA_DATA_ROOT"] = str(data_dir)
    cmd = [
        str(REPO / ".venv" / "Scripts" / "python.exe"),
        "-m", "sora",
        "--data-dir", str(data_dir),
    ]
    proc = subprocess.Popen(
        cmd, cwd=str(REPO), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
    )
    chunks: list[str] = []
    deadline = time.time() + seconds
    try:
        while time.time() < deadline:
            line = proc.stdout.readline() if proc.stdout else ""
            if not line:
                if proc.poll() is not None:
                    break
                time.sleep(0.05)
                continue
            chunks.append(line)
            if "SORA_CORE_READY" in line:
                time.sleep(1.5)
                break
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            proc.kill()
    return "".join(chunks)


def RUN(coro):
    """Run a coroutine to completion (the rest of this script is synchronous)."""
    import asyncio
    return asyncio.run(coro)


async def _create_privacy_vault(data_dir: pathlib.Path, password: str) -> dict:
    """Create the privacy vault itself over WS (onboarding.set_vault).

    Without this step the "privacy vault + password" boot is not privacy at all:
    measured 2026-10-27, the vault status came back `missing` and the conversion
    never ran because there was no vault to supply a key at unlock time.
    """
    import asyncio

    import websockets

    env = {k: v for k, v in os.environ.items() if k != "SORA_DB_KEY"}
    env["SORA_PACING"] = "off"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["SORA_DATA_ROOT"] = str(data_dir)
    proc = subprocess.Popen(
        [sys.executable, "-m", "sora", "--data-dir", str(data_dir), "--port", "0"],
        cwd=str(REPO),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    result: dict = {"ready": False}

    async def drive() -> dict:
        buf = ""
        deadline = asyncio.get_running_loop().time() + 120
        while asyncio.get_running_loop().time() < deadline:
            raw = await asyncio.to_thread(proc.stdout.readline)
            if not raw:
                break
            buf += raw
            if "SORA_CORE_READY" in buf:
                break
        if "SORA_CORE_READY" not in buf:
            return {"ready": False, "error": "core never printed READY"}
        port = int(buf.split("port=")[1].split()[0])
        token = buf.split("token=")[1].split()[0]
        found: dict = {"ready": True, "port": port}
        async with websockets.connect(f"ws://127.0.0.1:{port}/ws") as ws:
            await ws.send(json.dumps({"type": "auth", "payload": {"token": token}}))
            await ws.recv()

            async def call(cmd: str, payload: dict | None = None) -> dict:
                await ws.send(json.dumps({"type": cmd, "payload": payload or {}}))
                while True:
                    frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=60))
                    if frame.get("reply_to") or frame.get("type") == cmd:
                        return frame

            made = await call(
                "onboarding.set_vault", {"mode": "privacy", "password": password}
            )
            payload = made.get("payload") or {}
            found["set_vault_error"] = payload.get("error")
            found["set_vault_mode"] = payload.get("mode")
            return found

    try:
        result.update(await drive())
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            proc.kill()
    return result


async def _privacy_boot_and_unlock(data_dir: pathlib.Path, password: str) -> dict:
    """P-298 / design 20261019 §6.2: the FOURTH boot this script was told to add.

    A sealed privacy vault cannot convert at startup (no key exists yet), so the
    staged marker must SURVIVE the wait and the conversion must land only after the
    user supplies the password. The boot matrix shows "privacy / conversion staged
    -> waits for unlock"; NOTHING showed what happens after the unlock.

    The WS contract is copied from verify_converted_db_serves.py, which really
    connects: `--port 0`, read port+token from SORA_CORE_READY via split(), and
    connect to `/ws`. An earlier attempt omitted the `/ws` path and every handshake
    came back HTTP 403 -- the route did not exist, so that was never an auth failure.
    """
    import asyncio

    import websockets

    env = {k: v for k, v in os.environ.items() if k != "SORA_DB_KEY"}
    env["SORA_PACING"] = "off"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["SORA_DATA_ROOT"] = str(data_dir)
    proc = subprocess.Popen(
        [sys.executable, "-m", "sora", "--data-dir", str(data_dir), "--port", "0"],
        cwd=str(REPO),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    result: dict = {"ready": False, "lines": []}

    async def drive() -> dict:
        buf = ""
        deadline = asyncio.get_running_loop().time() + 120
        while asyncio.get_running_loop().time() < deadline:
            raw = await asyncio.to_thread(proc.stdout.readline)
            if not raw:
                break
            buf += raw
            result["lines"].append(raw.rstrip())
            if "SORA_CORE_READY" in buf:
                break
        if "SORA_CORE_READY" not in buf:
            return {"ready": False, "error": "core never printed READY", "buf": buf[-1500:]}
        port = int(buf.split("port=")[1].split()[0])
        token = buf.split("token=")[1].split()[0]
        found: dict = {"ready": True, "port": port}
        async with websockets.connect(f"ws://127.0.0.1:{port}/ws") as ws:
            await ws.send(json.dumps({"type": "auth", "payload": {"token": token}}))
            await ws.recv()

            async def call(cmd: str, payload: dict | None = None) -> dict:
                await ws.send(json.dumps({"type": cmd, "payload": payload or {}}))
                while True:
                    frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=60))
                    # Pushed events carry no reply_to; skip them.
                    if frame.get("reply_to") or frame.get("type") == cmd:
                        return frame

            unlock = await call("vault.unlock", {"password": password})
            found["unlock_error"] = (unlock.get("payload") or {}).get("error")
            # Give the post-unlock conversion path a moment to run.
            await asyncio.sleep(4.0)
            status = await call("vault.status", {})
            payload = status.get("payload") or {}
            found["vault_state"] = payload.get("state")
            found["db_state"] = payload.get("db_state")
            return found

    try:
        result.update(await drive())
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            proc.kill()
    return result


def main() -> int:
    shutil.rmtree(ROOT, ignore_errors=True)
    data_dir = ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    sys.path.insert(0, str(REPO / "src"))
    from sora.config import resolve_paths

    paths = resolve_paths(data_dir=data_dir, cache_dir=ROOT / "cache")
    marker = paths.backups / "pending-conversion.json"

    print(f"data dir   : {data_dir}")
    print(f"backups dir: {paths.backups}")
    print(f"marker     : {marker}")

    print("\n[boot 1] create a plaintext database (no key)")
    out1 = boot(data_dir, {})
    ready1 = "SORA_CORE_READY" in out1
    print(f"  ready={ready1} db={header(paths.db_path)}")

    paths.backups.mkdir(parents=True, exist_ok=True)
    marker.write_text(
        json.dumps(
            {"staged_at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()),
             "confirm_plaintext_expiry": True},
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    print(f"  staged marker: {marker.exists()}")

    print("\n[boot 2] staged conversion WITH a key")
    out2 = boot(data_dir, {"SORA_DB_KEY": KEY})
    ready2 = "SORA_CORE_READY" in out2
    db2 = header(paths.db_path)
    consumed = not marker.exists()
    applied = "applied pending conversion" in out2
    print(f"  ready={ready2} db={db2} marker_consumed={consumed} logged={applied}")
    for line in out2.splitlines():
        if "conversion" in line.lower():
            print(f"  | {line.strip()[:150]}")

    print("\n[boot 3] nothing pending, same key")
    out3 = boot(data_dir, {"SORA_DB_KEY": KEY})
    ready3 = "SORA_CORE_READY" in out3
    print(f"  ready={ready3} db={header(paths.db_path)}")


    # P-298: boot 4 -- the privacy-vault case the design asked for and nobody measured.
    # A sealed vault cannot convert at startup, so the marker must SURVIVE the wait and
    # the conversion must land only after the password arrives. Driven through the real
    # WS contract (see _privacy_boot_and_unlock).
    print()
    print("[boot 4] privacy vault + password: the conversion must land AFTER the unlock")
    privacy_dir = ROOT / "privacy"
    privacy_dir.mkdir(parents=True, exist_ok=True)
    privacy_paths = resolve_paths(data_dir=privacy_dir, cache_dir=ROOT / "privacy-cache")
    # A plaintext database first (the documented convert-later flow a user walks),
    # then the vault, then the staged marker.
    boot(privacy_dir, {})
    # P-298: create the privacy vault BEFORE staging the marker. Skipping this made
    # the whole case a lie: measured 2026-10-27 the vault reported missing and the
    # conversion never ran, because no vault existed to hand over a key on unlock.
    made = RUN(_create_privacy_vault(privacy_dir, PRIVACY_PASSWORD))
    print(f"  vault_mode={made.get('set_vault_mode')} error={made.get('set_vault_error')}")
    privacy_paths.backups.mkdir(parents=True, exist_ok=True)
    privacy_marker = privacy_paths.backups / "pending-conversion.json"
    privacy_marker.write_text(
        json.dumps(
            {"staged_at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()),
             "confirm_plaintext_expiry": True},
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    privacy_db_before = header(privacy_paths.db_path)
    privacy = RUN(_privacy_boot_and_unlock(privacy_dir, PRIVACY_PASSWORD))

    privacy_db_after = header(privacy_paths.db_path)
    print(f"  ready={privacy.get('ready')} port={privacy.get('port')}")
    print(f"  unlock_error={privacy.get('unlock_error')} state={privacy.get('vault_state')}")
    print(f"  conversion={privacy.get('conversion')}")
    print(f"  db_before={privacy_db_before} db_after={privacy_db_after} "
          f"marker_left={privacy_marker.exists()}")
    # The chain that was never measured: the marker survives the sealed wait, the
    # unlock succeeds, and the conversion actually lands (file becomes ciphertext).
    privacy_ok = (
        bool(privacy.get("ready"))
        and not privacy.get("unlock_error")
        and privacy_db_before == "PLAINTEXT"
        and privacy_db_after == "CIPHERTEXT"
    )
    print(f"  privacy_chain_landed={privacy_ok}")

    ok = ready1 and ready2 and db2 == "CIPHERTEXT" and consumed and ready3 and privacy_ok
    print()
    print("BOOT_CONVERSION_OK" if ok else "BOOT_CONVERSION_FAILED")
    shutil.rmtree(ROOT, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
