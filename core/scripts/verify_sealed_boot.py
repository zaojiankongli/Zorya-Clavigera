"""Does a key-less boot really WAIT, and does the unlock land the conversion?

WHY THIS EXISTS
---------------
The privacy-vault conversion has never landed: the boot matrix still records
"privacy / conversion staged -> db=PLAINTEXT marker_left=True". S2b makes such a
boot wait for the unlock instead of building an engine it cannot key, then finish
itself in the same process. That claim has four parts, and only a real Core can
show them:

  1. with SORA_SEALED_BOOT=1 the process still reaches READY, with the database
     PLAINTEXT and the marker untouched -- it WAITED, it did not half-convert;
  2. before the unlock, a command that needs the stores answers ``unavailable``;
  3. ``vault.unlock`` over the real WS is answered, and its reply ALREADY reports
     ``conversion_pending: false``;
  4. after it, the database IS encrypted, the marker is gone, and the SAME socket
     gets a real answer to the same command -- so the context really was swapped
     under a live connection.

Every check declares its expectation; a check with no expectation is a failure
(an earlier verifier in this repository had a scenario that asserted nothing and
passed for months).

Run with: uv run python scripts/verify_sealed_boot.py
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid

REPO = pathlib.Path(__file__).resolve().parents[2]
ROOT = REPO / "dist" / "_sealed_boot"
PASSWORD = "correct horse battery staple"
READY_RE = re.compile(r"SORA_CORE_READY .*?token=(\S+).*?port=(\d+)")

CHECKS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str) -> None:
    CHECKS.append((name, bool(ok), detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}  [{detail}]")


def header(p: pathlib.Path) -> str:
    if not p.exists():
        return "MISSING"
    return "PLAINTEXT" if p.read_bytes()[:16].startswith(b"SQLite format 3") else "ENCRYPTED"


class Core:
    """A live Core child, drained by a daemon thread (a blocking read on a live
    process that stopped printing never returns -- the deadline would never be
    consulted and this script would hang instead of reporting)."""

    def __init__(self, data_dir: pathlib.Path, extra_env: dict[str, str]) -> None:
        env = dict(os.environ)
        env.update(extra_env)
        env["PYTHONIOENCODING"] = "utf-8"
        env["SORA_DATA_ROOT"] = str(data_dir)
        env.pop("SORA_DB_KEY", None)
        self.lines: list[str] = []
        self.proc = subprocess.Popen(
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

        def _reader() -> None:
            stream = self.proc.stdout
            if stream is None:
                return
            try:
                for raw in stream:
                    self.lines.append(raw.rstrip("\n"))
            except (ValueError, OSError):
                pass

        threading.Thread(target=_reader, daemon=True).start()

    def wait_ready(self, seconds: float = 60.0) -> tuple[str, int] | None:
        deadline = time.time() + seconds
        while time.time() < deadline:
            for line in self.lines:
                if "SORA_CORE_READY" in line:
                    found = READY_RE.search(line)
                    if found:
                        return found.group(1), int(found.group(2))
            if self.proc.poll() is not None:
                return None
            time.sleep(0.05)
        return None

    def stop(self) -> None:
        try:
            self.proc.terminate()
            self.proc.wait(timeout=10)
        except Exception:  # noqa: BLE001 - a stuck child must not hang the report
            self.proc.kill()


def _envelope(type_: str, payload: dict) -> str:
    return json.dumps(
        {"v": 1, "id": str(uuid.uuid4()), "revision": 0, "type": type_, "payload": payload}
    )


async def drive(port: int, token: str) -> dict[str, dict]:
    """Auth, ask something only the assembled runtime can answer, unlock, ask again."""
    from websockets.asyncio.client import connect

    out: dict[str, dict] = {}
    async with connect(f"ws://127.0.0.1:{port}/ws", open_timeout=20) as ws:
        await ws.send(_envelope("auth", {"token": token}))
        out["auth"] = json.loads(await asyncio.wait_for(ws.recv(), timeout=20))

        await ws.send(_envelope("core.snapshot", {}))
        out["sealed"] = json.loads(await asyncio.wait_for(ws.recv(), timeout=20))

        # S4: the frame the shell renders its unlock screen from. Before it, the shell
        # had to INFER "waiting" by matching an error code, and it got it wrong (the
        # sealed window appeared as an app-level red banner). This asks Core directly.
        await ws.send(_envelope("vault.status", {}))
        out["status"] = json.loads(await asyncio.wait_for(ws.recv(), timeout=20))

        await ws.send(_envelope("vault.unlock", {"password": PASSWORD}))
        out["unlock"] = json.loads(await asyncio.wait_for(ws.recv(), timeout=120))

        # SAME socket: this is the emitter/holder-swap property in the flesh.
        await ws.send(_envelope("core.snapshot", {}))
        out["after"] = json.loads(await asyncio.wait_for(ws.recv(), timeout=30))
    return out


def prepare(data_dir: pathlib.Path) -> object:
    """A real privacy-vault install: plaintext database, then a staged conversion."""
    from sora.config import resolve_paths
    from sora.continuity.vault import Vault
    from sora.store import apply_migrations, create_engine, dispose_engine
    from sora.store.backup import PENDING_CONVERSION_FILE, stage_conversion

    paths = resolve_paths(data_dir=data_dir).ensure()
    Vault(paths.vault_path).create_privacy(password=PASSWORD)

    async def _migrate() -> None:
        engine = await create_engine(paths.db_path)
        try:
            await apply_migrations(engine)
        finally:
            await dispose_engine(engine)

    asyncio.run(_migrate())
    staged = stage_conversion(paths, confirm_plaintext_expiry=True)
    if staged.get("staged") is not True:
        raise SystemExit(f"could not stage the conversion: {staged}")
    assert (paths.backups / PENDING_CONVERSION_FILE).exists()
    return paths


def main() -> int:
    # P-378: this script spawns children, and on this machine
    # `tempfile.gettempdir()` resolves to `core/` (measured) -- the child inherits
    # TEMP/TMP, so the redirect has to happen before anything is created or spawned.
    # P-379: `or_force` also covers the case the probing pin cannot -- it returns None
    # when every candidate base refuses the probe write, and that used to be read here
    # as "proceed".
    from sora.scratch import pin_scratch_root_or_force

    pin_scratch_root_or_force()
    # A perf_all member must not go red on a machine where the optional driver is
    # absent (AGENTS.md: `uv sync` removes sqlcipher3). Say "skipped" instead of
    # pretending an encrypted-database check ran.
    try:
        import sqlcipher3  # noqa: F401
    except Exception:  # noqa: BLE001 - any import failure means "not available"
        print("SEALED_BOOT_VERIFY_SKIPPED: sqlcipher3 is not installed")
        return 0

    sys.path.insert(0, str(REPO / "core" / "src"))
    shutil.rmtree(ROOT, ignore_errors=True)
    ROOT.mkdir(parents=True, exist_ok=True)
    data_dir = ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    core: Core | None = None
    try:
        from sora.store.backup import PENDING_CONVERSION_FILE

        paths = prepare(data_dir)
        db, marker = paths.db_path, paths.backups / PENDING_CONVERSION_FILE  # type: ignore[attr-defined]
        check("the install starts as plaintext with a staged conversion",
              header(db) == "PLAINTEXT" and marker.exists(),
              f"db={header(db)} marker={marker.exists()}")

        core = Core(data_dir, {"SORA_SEALED_BOOT": "1"})
        ready = core.wait_ready()
        check("a sealed boot still reaches READY", ready is not None,
              "READY seen" if ready else "no SORA_CORE_READY within 60s")
        check("it WAITED: the database is still plaintext and the marker is intact",
              header(db) == "PLAINTEXT" and marker.exists(),
              f"db={header(db)} marker={marker.exists()}")

        if ready is not None:
            token, port = ready
            out = asyncio.run(drive(port, token))
            check("the socket authenticates during the sealed window",
                  out["auth"].get("type") == "hello.ack", str(out["auth"].get("type")))
            check("a store-backed command answers unavailable while sealed",
                  out["sealed"].get("type") == "error"
                  and out["sealed"].get("payload", {}).get("code") == "unavailable",
                  f"{out['sealed'].get('type')}/{out['sealed'].get('payload', {}).get('code')}")
            status = out["status"].get("payload", {})
            check("the sealed boot SAYS it is blocked, so the shell need not guess",
                  out["status"].get("type") == "vault.state"
                  and status.get("startup_blocked") is True
                  and status.get("startup_block_reason") == "vault-locked",
                  f"startup_blocked={status.get('startup_blocked')} "
                  f"reason={status.get('startup_block_reason')}")
            unlock = out["unlock"]
            check("the unlock is answered with the finished conversion state",
                  unlock.get("type") == "vault.state"
                  and unlock.get("payload", {}).get("conversion_pending") is False,
                  f"{unlock.get('type')} conversion_pending="
                  f"{unlock.get('payload', {}).get('conversion_pending')}")
            unlock_payload = unlock.get("payload", {})
            check("the unlock frame ends the block and reports the ENCRYPTED file",
                  unlock_payload.get("startup_blocked") is False
                  and unlock_payload.get("db_encrypted") is True,
                  f"startup_blocked={unlock_payload.get('startup_blocked')} "
                  f"db_encrypted={unlock_payload.get('db_encrypted')}")
            check("the SAME socket is then served by the assembled runtime",
                  out["after"].get("type") != "error",
                  str(out["after"].get("type")))

        # The files, after the completion ran in-process.
        check("the conversion LANDED", header(db) == "ENCRYPTED" and not marker.exists(),
              f"db={header(db)} marker={marker.exists()}")
    finally:
        if core is not None:
            core.stop()
        shutil.rmtree(ROOT, ignore_errors=True)

    bad = [c for c in CHECKS if not c[1]]
    print()
    if bad:
        print("SEALED_BOOT_VERIFY_FAILED:")
        for name, _ok, detail in bad:
            print(f"  - {name} [{detail}]")
        return 1
    print("SEALED_BOOT_VERIFY_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
