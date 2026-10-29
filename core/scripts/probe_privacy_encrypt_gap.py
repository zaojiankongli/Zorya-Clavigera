"""P-301 probe: is the privacy-vault gap one missing call, or a broken chain?

The defect (privacy-vault-does-not-encrypt-20261017.md) is that setting a privacy
vault leaves state.db PLAINTEXT. P-298 already proved a staged conversion DOES land
after a privacy vault unlocks. So the question this probe answers is narrow:

    if the only thing missing is stage_conversion() at set_vault time, then staging
    it manually before the vault is created must produce a CIPHERTEXT database.

Runs a real Core, real WS, two restarts, and prints one JSON line.
"""
from __future__ import annotations

import asyncio
import json
import os
import pathlib
import shutil
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parents[1]
ROOT = REPO / "dist" / "_p301"
PASSWORD = "correct horse battery staple"


def header(path: pathlib.Path) -> str:
    if not path.exists():
        return "<missing>"
    return "PLAINTEXT" if path.read_bytes()[:15] == b"SQLite format 3" else "CIPHERTEXT"


async def session(data_dir: pathlib.Path, fn) -> object:
    import websockets

    env = {k: v for k, v in os.environ.items() if k != "SORA_DB_KEY"}
    env["SORA_PACING"] = "off"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["SORA_DATA_ROOT"] = str(data_dir)
    proc = subprocess.Popen(
        [sys.executable, "-m", "sora", "--data-dir", str(data_dir), "--port", "0"],
        cwd=str(REPO), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
    )
    try:
        buf = ""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 120
        while loop.time() < deadline:
            raw = await asyncio.to_thread(proc.stdout.readline)
            if not raw:
                break
            buf += raw
            if "SORA_CORE_READY" in buf:
                break
        if "SORA_CORE_READY" not in buf:
            raise RuntimeError("core never printed READY")
        port = int(buf.split("port=")[1].split()[0])
        token = buf.split("token=")[1].split()[0]
        async with websockets.connect(f"ws://127.0.0.1:{port}/ws") as ws:
            await ws.send(json.dumps({"type": "auth", "payload": {"token": token}}))
            await ws.recv()

            async def call(cmd: str, payload: dict | None = None) -> dict:
                await ws.send(json.dumps({"type": cmd, "payload": payload or {}}))
                while True:
                    frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=60))
                    if frame.get("reply_to") or frame.get("type") == cmd:
                        return frame

            return await fn(ws, call)
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            proc.kill()


async def main() -> int:
    # P-378: this script spawns children, and on this machine
    # `tempfile.gettempdir()` resolves to `core/` (measured) -- the child inherits
    # TEMP/TMP, so the redirect has to happen before anything is created or spawned.
    # P-379: `or_force` also covers the case the probing pin cannot -- it returns None
    # when every candidate base refuses the probe write, and that used to be read here
    # as "proceed".
    from sora.scratch import pin_scratch_root_or_force

    pin_scratch_root_or_force()
    shutil.rmtree(ROOT, ignore_errors=True)
    data_dir = ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(REPO / "src"))
    from sora.config import resolve_paths
    from sora.store.backup import stage_conversion

    paths = resolve_paths(data_dir=data_dir, cache_dir=ROOT / "cache")
    paths.ensure()

    async def boot1(ws, call):
        await call("conversation.send", {"text": "记住：我的猫叫豆豆", "offline": True})
        return None

    await session(data_dir, boot1)
    print(f"after boot1: db={header(paths.db_path)}")

    staged = stage_conversion(paths, confirm_plaintext_expiry=True)
    print(f"stage_conversion: {staged}")

    async def boot2(ws, call):
        return await call("onboarding.set_vault", {"mode": "privacy", "password": PASSWORD})

    await session(data_dir, boot2)
    print(f"after vault created: db={header(paths.db_path)}")

    async def boot3(ws, call):
        unlock = await call("vault.unlock", {"password": PASSWORD})
        await asyncio.sleep(4.0)
        status = await call("vault.status", {})
        return {
            "unlock_error": (unlock.get("payload") or {}).get("error"),
            "state": (status.get("payload") or {}).get("state"),
        }

    result = await session(data_dir, boot3)
    final = header(paths.db_path)
    print(f"after unlock: {result} db={final}")
    verdict = final == "CIPHERTEXT"
    print("PROBE_ONE_MISSING_CALL" if verdict else "PROBE_CHAIN_BROKEN")
    return 0 if verdict else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))