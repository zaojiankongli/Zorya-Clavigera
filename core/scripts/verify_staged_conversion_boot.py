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
            # The snapshot carries vault_mode / vault_exists, not mode: the first
            # version guessed the field name and printed None for a vault that existed.
            found["set_vault_mode"] = payload.get("vault_mode")
            found["set_vault_exists"] = payload.get("vault_exists")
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

    # P-299: the WRONG-PASSWORD path. This is the branch a privacy-vault user is most
    # likely to actually walk, and it was never measured. Three things must hold:
    #   1. a wrong password is refused and SAID SO (not a crash, not a silent no-op);
    #   2. the staged conversion does NOT land -- no key exists, so converting would
    #      mean writing ciphertext the user cannot open;
    #   3. the marker is still there and the database is still plaintext, i.e. a later
    #      correct unlock can still do the conversion. A wrong password must not
    #      destroy the pending request.
    print()
    print("[boot 5] privacy vault + WRONG password: refuse, do not convert, keep the marker")
    # A FRESH data dir on purpose: boot 4 already converted its database to ciphertext,
    # and re-staging a marker on an already-encrypted file would make "did it convert?"
    # unanswerable -- the first version did exactly that and reported CIPHERTEXT, which
    # says nothing about the wrong-password branch.
    wrong_dir = ROOT / "privacy-wrong"
    wrong_dir.mkdir(parents=True, exist_ok=True)
    wrong_paths = resolve_paths(data_dir=wrong_dir, cache_dir=ROOT / "wrong-cache")
    boot(wrong_dir, {})
    RUN(_create_privacy_vault(wrong_dir, PRIVACY_PASSWORD))
    wrong_paths.backups.mkdir(parents=True, exist_ok=True)
    wrong_marker = wrong_paths.backups / "pending-conversion.json"
    wrong_marker.write_text(
        json.dumps(
            {"staged_at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()),
             "confirm_plaintext_expiry": True},
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    wrong_db_before = header(wrong_paths.db_path)
    wrong = RUN(_privacy_boot_and_unlock(wrong_dir, "definitely-not-the-password"))
    wrong_db_after = header(wrong_paths.db_path)
    print(f"  ready={wrong.get('ready')} unlock_error={wrong.get('unlock_error')}")
    print(
        f"  state={wrong.get('vault_state')} "
        f"db_before={wrong_db_before} db_after={wrong_db_after}"
    )
    print(f"  marker_left={wrong_marker.exists()}")
    # A wrong password does NOT come back as an error frame: vault.unlock replies with
    # the resulting VaultStatus, which stays `sealed`. Measured 2026-10-28 -- the first
    # version asserted `unlock_error is not None` and failed for that reason alone,
    # which is a wrong assertion, not a product defect. The honest rule is "the vault
    # did not open, nothing was converted, and the pending request survived".
    wrong_ok = (
        bool(wrong.get("ready"))
        and wrong.get("vault_state") != "unlocked"   # stayed sealed: not opened
        and wrong_db_after == "PLAINTEXT"            # did NOT convert
        and wrong_marker.exists()                    # pending request survived
    )
    print(f"  wrong_password_refused_cleanly={wrong_ok}")

    # And the request must still be serviceable afterwards: the correct password on the
    # very same data dir must land the conversion. Without this, "the marker survived"
    # could be true of a marker that nothing will ever pick up.
    print()
    print("[boot 6] same data dir + CORRECT password: the surviving request still lands")
    recover = RUN(_privacy_boot_and_unlock(wrong_dir, PRIVACY_PASSWORD))
    recover_db_after = header(wrong_paths.db_path)
    recover_ok = (
        bool(recover.get("ready"))
        and not recover.get("unlock_error")
        and recover_db_after == "CIPHERTEXT"
    )
    print(f"  unlock_error={recover.get('unlock_error')} state={recover.get('vault_state')}")
    print(f"  db_after={recover_db_after} marker_left={wrong_marker.exists()}")
    print(f"  deferred_request_recovered={recover_ok}")

    # P-300: repeated wrong passwords must not ACCUMULATE damage. The product spec says
    # a wrong password "does not destroy the original vault" (roadmap 11-series:557) and
    # that the vault meta is byte-identical after a failed unlock (handoff 4160). There
    # is deliberately NO attempt counter or lockout in Vault.unlock -- this is a local
    # offline file, not a remote login -- so what must be proven is precisely that the
    # absence of a lockout is still fail-closed: N refusals, then the right password
    # opens it and the vault meta never changed.
    print()
    print("[boot 7] three consecutive wrong passwords, then the right one")
    repeat_dir = ROOT / "privacy-repeat"
    repeat_dir.mkdir(parents=True, exist_ok=True)
    repeat_paths = resolve_paths(data_dir=repeat_dir, cache_dir=ROOT / "repeat-cache")
    boot(repeat_dir, {})
    RUN(_create_privacy_vault(repeat_dir, PRIVACY_PASSWORD))
    meta_before = repeat_paths.vault_path.read_bytes()
    attempts: list[dict] = []
    for index in range(3):
        attempt = RUN(_privacy_boot_and_unlock(repeat_dir, f"wrong-password-{index}"))
        attempts.append(attempt)
        print(f"  attempt {index + 1}: state={attempt.get('vault_state')}")
    meta_after_refusals = repeat_paths.vault_path.read_bytes()
    final = RUN(_privacy_boot_and_unlock(repeat_dir, PRIVACY_PASSWORD))
    print(f"  final: state={final.get('vault_state')} unlock_error={final.get('unlock_error')}")
    print(f"  meta_unchanged={meta_after_refusals == meta_before}")
    repeat_ok = (
        all(a.get("vault_state") != "unlocked" for a in attempts)  # every refusal refused
        and meta_after_refusals == meta_before                     # nothing was rewritten
        and final.get("vault_state") == "unlocked"                  # right one still opens
        and not final.get("unlock_error")
    )
    print(f"  repeated_refusals_fail_closed={repeat_ok}")

    ok = (
        ready1 and ready2 and db2 == "CIPHERTEXT" and consumed and ready3
        and privacy_ok and wrong_ok and recover_ok and repeat_ok
    )
    print()
    print("BOOT_CONVERSION_OK" if ok else "BOOT_CONVERSION_FAILED")
    shutil.rmtree(ROOT, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
