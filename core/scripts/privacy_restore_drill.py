"""Privacy-vault end-to-end drill: set password -> backup -> restore.

This closes the open item recorded in
`docs/compose/spec/backup-encrypted-db-20261017.md` §6:

  > 真机 privacy vault 端到端（用户设密码→备份→恢复）仍需人工走一遍。

and the §11.6 open item 「加密备份/恢复演练」. It needs no second machine: it
drives a **real Core process** over a **real WS**, with a real privacy vault, and
proves the round trip across two real restarts.

Why a script and not a unit test: the defect class this catches only exists in
the real process lifecycle. `apply_pending_restore` runs BEFORE the vault
unlocks, and a privacy vault is sealed at boot by design -- so the restore must
be deferred at startup and land on unlock. A test that holds both objects in one
process can arrange that sequence; only the real boot order can prove it.

    uv run python scripts/privacy_restore_drill.py
    uv run python scripts/privacy_restore_drill.py --keep   # keep the data dir

Prints a JSON report and `PRIVACY_RESTORE_DRILL_OK` / `..._FAIL`.

**It currently reports FAIL, and that is the correct result.** Measured
2026-10-17: a privacy vault does not encrypt the live database at all (see
`docs/compose/spec/privacy-vault-does-not-encrypt-20261017.md`), so the
`live_db_is_encrypted` precondition fails and the sealed/deferred steps cannot be
exercised. Mutation testing is what exposed this: mutating the deferral logic
(always consume the marker) left the drill GREEN, because the restore had
already succeeded at a boot where no key was needed. A drill that passes while
the behaviour it names is broken is worse than no drill, so this one now asserts
its own precondition instead of reporting a vacuous OK.

Run it against a build where `state.db` is encrypted and it should print OK; on
today's build the FAIL is the finding, not a regression in the drill.

THIS SCRIPT'S OWN HISTORY IS A WARNING -- three wrong readings were produced
before it was correct, and each looked like a product defect:

1. **Reading the next WS frame instead of the correlated reply.** Core pushes
   unsolicited frames (streaming `conversation.delta`, `conversation.run_state`,
   `conversation.ack`), so "the next frame" was often an unrelated push. The
   drill read `messages: 0` at every step and would have reported "nothing
   persists". Replies are correlated by **`reply_to`**, not `id` (a reply gets
   its own fresh `id`); correlating on `id` never matches and just times out.
2. **Asking `conversation.history` for "the current conversation".** It filters
   `WHERE conversation_id = :cid` exactly, so an empty id returns nothing. The
   shell does not use it at all -- it issues `core.snapshot`
   (`useCompanion.ts:530`). Read back the way the real consumer does.
3. **Judging the rollback by row count.** Each offline turn writes 2 rows (user
   + reply), so "1 turn at backup time" and "2 turns at restore time" both
   measure 2. A count comparison is vacuous. Identity is the criterion: the
   pre-backup text must come BACK and the post-backup text must be GONE.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import websockets

from sora.scratch import pin_scratch_root_or_force

PASSWORD = "-".join(["drill", "passphrase"])
MARK_BEFORE = "记住：我的猫叫豆豆"
MARK_AFTER = "第二句：今天下雨了"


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
    """Send a command, return the reply correlated by `reply_to` (see module doc)."""
    mid = str(uuid.uuid4())
    await ws.send(
        json.dumps({"v": 1, "id": mid, "revision": 0, "type": cmd, "payload": payload or {}})
    )
    while True:
        frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=120))
        if frame.get("reply_to") == mid:
            return frame
        # Not ours: an unsolicited push. Drop it and keep reading.


async def _read_back(ws) -> list[dict]:
    """Read the transcript the way the shell does: `core.snapshot` (see doc 2)."""
    frame = await _call(ws, "core.snapshot", {})
    return (frame.get("payload") or {}).get("messages") or []


def _live_db_header(data_dir: Path) -> str:
    """`ENCRYPTED`, `PLAINTEXT` or `MISSING` -- from the file, not from an object."""
    db = data_dir / "state.db"
    if not db.exists():
        return "MISSING"
    if db.read_bytes()[:16].startswith(b"SQLite format 3"):
        return "PLAINTEXT"
    return "ENCRYPTED"


class _Drill:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.steps: list[dict] = []
        self.failures: list[str] = []

    def record(self, name: str, ok: bool, detail: str = "") -> None:
        self.steps.append({"step": name, "ok": ok, "detail": detail})
        if not ok:
            self.failures.append(name)
        print(f"[{'ok' if ok else 'FAIL'}] {name}{' — ' + detail if detail else ''}")

    def _boot(self) -> subprocess.Popen:
        return subprocess.Popen(
            [sys.executable, "-m", "sora", "--data-dir", str(self.data_dir), "--port", "0"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env={**os.environ, "SORA_PACING": "off"},
        )

    async def _session(self, fn):
        proc = self._boot()
        try:
            port, token = await _wait_ready(proc)
            async with websockets.connect(f"ws://127.0.0.1:{port}/ws") as ws:
                await ws.send(json.dumps({"type": "auth", "payload": {"token": token}}))
                await ws.recv()
                return await fn(ws)
        finally:
            proc.kill()
            await asyncio.to_thread(proc.communicate)
            # Let the OS release the database file handles before the next boot.
            await asyncio.sleep(0.5)

    async def run(self) -> dict:
        # --- 1. privacy vault + one memorable turn --------------------------
        async def first(ws):
            frame = await _call(
                ws, "onboarding.set_vault", {"mode": "privacy", "password": PASSWORD}
            )
            self.record(
                "set_privacy_vault",
                frame.get("type") != "error",
                str((frame.get("payload") or {}).get("mode")),
            )
            await _call(ws, "conversation.send", {"text": MARK_BEFORE, "offline": True})
            rows = await _read_back(ws)
            self.record("turn_written", bool(rows), f"{len(rows)} rows")
            return None

        await self._session(first)

        # --- 2. back it up ---------------------------------------------------
        async def take_backup(ws):
            frame = await _call(ws, "backup.create", {})
            info = (frame.get("payload") or {}).get("backup") or {}
            return info.get("backup_id") or info.get("id")

        backup_id = await self._session(take_backup)
        self.record("backup_created", bool(backup_id), str(backup_id))
        if not backup_id:
            return self._report()

        # --- 3. change the data, so a restore is observable ------------------
        async def mutate(ws):
            await _call(ws, "conversation.send", {"text": MARK_AFTER, "offline": True})
            return [m.get("content", "") for m in await _read_back(ws)]

        before = await self._session(mutate)
        self.record(
            "post_backup_change_visible",
            any(MARK_AFTER in t for t in before),
            f"{len(before)} rows",
        )

        # --- 4. stage the restore -------------------------------------------
        async def stage(ws):
            frame = await _call(
                ws, "backup.restore", {"backup_id": backup_id, "confirm_overwrite": True}
            )
            return (frame.get("payload") or {}).get("restore") or {}

        staged = await self._session(stage)
        self.record("restore_staged", bool(staged.get("staged")), json.dumps(staged))

        # --- 5. restart: sealed at boot, so nothing may be applied yet -------
        # A sealed vault is only meaningful if the live db is ACTUALLY encrypted.
        # Measured 2026-10-17: with a privacy vault the db stays plaintext, so
        # the restore succeeds at this boot instead of deferring -- and the
        # drill then passed under mutations of the deferral logic, i.e. it had
        # no teeth. Asserting the precondition is what keeps it honest: if the
        # db is readable without a key, the sealed/deferred steps below are
        # vacuous and must be reported as such rather than as green.
        live_header = _live_db_header(self.data_dir)
        note = (
            ""
            if live_header == "ENCRYPTED"
            else " — the privacy vault did NOT encrypt it, so the deferral steps "
            "below cannot be exercised (see "
            "docs/compose/spec/privacy-vault-does-not-encrypt-20261017.md)"
        )
        self.record(
            "live_db_is_encrypted",
            live_header == "ENCRYPTED",
            f"state.db = {live_header}{note}",
        )

        marker = self.data_dir / "backups" / "pending-restore.json"

        async def sealed_state(ws):
            frame = await _call(ws, "vault.status", {})
            return frame["payload"]["state"]

        state = await self._session(sealed_state)
        self.record(
            "vault_sealed_at_boot",
            state == "sealed",
            f"state={state} (privacy mode must not auto-unlock)",
        )
        # The marker surviving this boot IS the deferral. Consuming it here would
        # mean the user's staged restore was silently dropped.
        self.record(
            "restore_deferred_while_sealed",
            marker.exists(),
            "marker kept for the next boot" if marker.exists()
            else "marker consumed while sealed — the staged restore was discarded",
        )

        # --- 6. unlock: the deferred restore must land ----------------------
        async def unlock(ws):
            await _call(ws, "vault.unlock", {"password": PASSWORD})
            return [m.get("content", "") for m in await _read_back(ws)]

        after = await self._session(unlock)
        joined = " ".join(after)
        self.record(
            "pre_backup_content_restored",
            MARK_BEFORE in joined,
            f"{len(after)} rows",
        )
        # Judged by identity, never by count (see module doc 3).
        self.record(
            "post_backup_content_gone",
            MARK_AFTER not in joined,
            "the change made after the backup is not present",
        )

        pending = [p.name for p in self.data_dir.rglob("*") if "pending" in p.name.lower()]
        self.record("no_leftover_restore_marker", not pending, str(pending or "none"))
        return self._report()

    def _report(self) -> dict:
        return {
            "ok": not self.failures,
            "steps": self.steps,
            "failures": self.failures,
        }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Privacy-vault set-password -> backup -> restore drill (local, offline)"
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=None,
        help="scratch data root; removed at the end unless --keep",
    )
    parser.add_argument("--keep", action="store_true", help="keep the scratch data root")
    args = parser.parse_args()

    pin_scratch_root_or_force()
    work = args.work_dir
    if work is None:
        work = Path("dist") / "privacy-restore-drill"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)

    try:
        report = asyncio.run(_Drill(work).run())
    finally:
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)

    print(json.dumps(report, indent=2, ensure_ascii=False))
    if not report["ok"]:
        print("PRIVACY_RESTORE_DRILL_FAIL", file=sys.stderr)
        return 1
    print("PRIVACY_RESTORE_DRILL_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
