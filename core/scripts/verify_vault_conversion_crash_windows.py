"""Do the staged conversion's crash windows really recover? (design §4.4 / U4)

Run: uv run python scripts/verify_vault_conversion_crash_windows.py

WHY THIS EXISTS
---------------
`privacy-vault-conversion-design-20261019.md` §4.4 states, from reading code, that a
crash before the conversion, after the swap but before the marker is consumed, and after
the swap but before the stale sidecars are dropped, all leave recoverable states. U4
adds that the third one cannot even be detected reliably because a WAL header is
identical for plaintext and encrypted databases (confirmed empirically 2026-10-19:
both start `377f0682...`; only page frames are encrypted).

None of those three claims had been measured. A claim about a crash cannot be tested
in-process, so `sora.store.crash_hook.maybe_crash` hard-exits (`os._exit`) at one named
point when `SORA_CONVERSION_CRASH_AT` says so. This script:

1. builds a plaintext database with a staged conversion marker (explicit `SORA_DB_KEY`);
2. boots the real Core with the crash point armed and asserts the post-crash disk shape;
3. boots it again WITHOUT the crash point and asserts the recovery result;
4. checks the recovered database is really readable with the key.

Each window declares its expected shape; a case with no expectation is a FAILURE, not a
pass (the repository's "a verifier that asserts nothing passes for months" lesson).
The third window also RECORDS the stale-sidecar shape rather than assuming it: the
design's risk assessment (R3) depends on sidecars surviving the pre-swap checkpoint,
which measurement may show they do not.

Exit 0 with `CONVERSION_CRASH_WINDOWS_OK` only when all three windows recover.
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time

REPO = pathlib.Path(__file__).resolve().parents[2]
ROOT = REPO / "dist" / "_conversion_crash"
KEY = "crash-window-key-0123456789"
CRASH_EXIT = 89
READY_TIMEOUT_S = 120
BOOT_TIMEOUT_S = 180
OUTCOME_FILE = "last-conversion-outcome.json"
MARKER = "pending-conversion.json"

#: window -> (crash point, expected post-crash db state, expected marker after crash)
WINDOWS: dict[str, tuple[str, str, bool]] = {
    "before-swap": ("before-swap", "PLAINTEXT", True),
    "after-swap": ("after-swap", "ENCRYPTED", True),
    "after-adopt": ("after-adopt", "ENCRYPTED", True),
}

CHECKS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str) -> None:
    CHECKS.append((name, bool(ok), detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}  [{detail}]")


def header(path: pathlib.Path) -> str:
    if not path.exists():
        return "MISSING"
    return "PLAINTEXT" if path.read_bytes()[:16].startswith(b"SQLite format 3") else "ENCRYPTED"


def sidecars(db: pathlib.Path) -> dict[str, int | None]:
    out: dict[str, int | None] = {}
    for suffix in ("-wal", "-shm"):
        p = pathlib.Path(str(db) + suffix)
        out[suffix] = p.stat().st_size if p.exists() else None
    return out


def readable_with_key(db: pathlib.Path, label: str) -> bool:
    """Open a COPY (db + sidecars) with the key; retried because the serving Core was
    just force-killed and Windows can hold its handles for a moment.

    Reading a copy is deliberate: it proves the durable bytes are usable without
    racing the dying process's locks, and it keeps the check independent of whether
    the killed Core was mid-checkpoint. Measured on the first runs: opening the live
    path right after `taskkill /F` intermittently raised "disk I/O error" while the
    same bytes opened cleanly a moment later.
    """
    import shutil as _shutil
    import tempfile

    last = ""
    for attempt in range(10):
        # Explicit dir= under this run's own root (dist/, gitignored): a bare
        # mkdtemp follows the ambient root, which on this machine falls back to
        # core/ -- tests/test_temp_root.py's script predicate caught exactly that
        # on this file's first full-suite run.
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="crash-read-", dir=str(ROOT)))
        try:
            copy = tmp / db.name
            _shutil.copy2(db, copy)
            for suffix in ("-wal", "-shm"):
                side = pathlib.Path(str(db) + suffix)
                if side.exists():
                    _shutil.copy2(side, pathlib.Path(str(copy) + suffix))
            try:
                import sqlcipher3

                con = sqlcipher3.connect(copy)
                try:
                    con.execute(f"PRAGMA key='{KEY}'")
                    rows = con.execute("SELECT count(*) FROM sqlite_master").fetchone()
                    ok = bool(rows and rows[0] > 0)
                    if not ok:
                        print(f"    readability({label}): sqlite_master count={rows}")
                    return ok
                finally:
                    con.close()
            except Exception as exc:  # noqa: BLE001 - unreadable is the answer
                last = f"{type(exc).__name__}: {exc}"
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)
        time.sleep(0.3 * (attempt + 1))
    print(f"    readability({label}) failed after retries: {last}")
    return False


def prepare(data_dir: pathlib.Path) -> None:
    """Plaintext database + staged conversion marker, no vault."""
    import asyncio

    from sora.config import resolve_paths
    from sora.store import apply_migrations, create_engine, dispose_engine
    from sora.store.backup import stage_conversion

    paths = resolve_paths(data_dir=data_dir, cache_dir=data_dir / "cache")
    paths.root.mkdir(parents=True, exist_ok=True)
    paths.backups.mkdir(parents=True, exist_ok=True)

    async def build() -> None:
        engine = await create_engine(paths.db_path)
        try:
            await apply_migrations(engine)
        finally:
            await dispose_engine(engine)

    asyncio.run(build())
    stage_conversion(paths, confirm_plaintext_expiry=True)


def _reader(proc: subprocess.Popen[str], lines: list[str]) -> None:
    stream = proc.stdout
    if stream is None:
        return
    try:
        for line in stream:
            lines.append(line)
    except Exception:  # noqa: BLE001 - the process died; that is expected here
        pass


def boot(
    data_dir: pathlib.Path, crash_at: str | None, *, wait_ready: bool
) -> tuple[int, list[str]]:
    env = dict(os.environ)
    env["SORA_DB_KEY"] = KEY
    env.pop("SORA_DATA_ROOT", None)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    if crash_at is None:
        env.pop("SORA_CONVERSION_CRASH_AT", None)
    else:
        env["SORA_CONVERSION_CRASH_AT"] = crash_at

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "sora",
            "--data-dir",
            str(data_dir),
            "--host",
            "127.0.0.1",
            "--port",
            "0",
        ],
        cwd=str(REPO / "core"),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    lines: list[str] = []
    thread = threading.Thread(target=_reader, args=(proc, lines), daemon=True)
    thread.start()

    deadline = time.monotonic() + (READY_TIMEOUT_S if wait_ready else BOOT_TIMEOUT_S)
    ready = False
    while time.monotonic() < deadline:
        if any("SORA_CORE_READY" in line for line in lines):
            ready = True
            break
        if proc.poll() is not None:
            break
        time.sleep(0.2)

    if wait_ready and ready and proc.poll() is None:
        # Stop the serving Core. taskkill /T so nothing is left holding the loopback
        # port (the repository's "a gate must not leave a tree behind" rule).
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            capture_output=True,
            timeout=60,
        )
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
    else:
        try:
            proc.wait(timeout=BOOT_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
                timeout=60,
            )
            proc.kill()
            proc.wait()
    return (proc.returncode if proc.returncode is not None else -1), lines


def run_window(name: str) -> None:
    point, expected_db, expected_marker = WINDOWS[name]
    data_dir = ROOT / name
    shutil.rmtree(data_dir, ignore_errors=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    prepare(data_dir)
    # `--data-dir` names the DATA LEAF (config.resolve_paths: "data-dir is the data
    # leaf; siblings live under its parent root"), so the database is <data_dir>/state.db
    # and backups are <data_dir>/backups. The first run of this script assumed the
    # shell layout (<root>/data/...) and read MISSING for every window.
    db = data_dir / "state.db"
    marker = data_dir / "backups" / MARKER
    outcome_path = data_dir / "backups" / OUTCOME_FILE
    check(f"{name}: install starts plaintext with a staged conversion",
          header(db) == "PLAINTEXT" and marker.exists(),
          f"db={header(db)} marker={marker.exists()}")

    code, lines = boot(data_dir, point, wait_ready=False)
    check(f"{name}: the injected crash really killed the process",
          code == CRASH_EXIT, f"exit={code}")
    after = {
        "db": header(db),
        "marker": marker.exists(),
        "candidate": sorted(p.name for p in data_dir.glob("*.enc-candidate*")),
        "sidecars": sidecars(db),
    }
    print(f"    post-crash: {json.dumps(after, ensure_ascii=True)}")
    check(f"{name}: post-crash database is {expected_db}",
          after["db"] == expected_db, after["db"])
    check(f"{name}: post-crash marker state is {expected_marker}",
          after["marker"] is expected_marker, str(after["marker"]))
    if name == "after-swap":
        # The design's R3/U4 risk: a stale plaintext WAL surviving beside the new
        # encrypted file. Measure it instead of assuming: the pre-swap checkpoint makes
        # the sidecars go away, so this asserts the feared state is EMPTY at the crash.
        check("after-swap: the pre-swap checkpoint left no stale sidecar at the crash",
              all(size in (None, 0) for size in after["sidecars"].values()),
              json.dumps(after["sidecars"]))

    code2, lines2 = boot(data_dir, None, wait_ready=True)
    ready = any("SORA_CORE_READY" in line for line in lines2)
    check(f"{name}: the recovery boot reaches READY", ready, f"exit={code2}")
    check(f"{name}: the marker is consumed on recovery", not marker.exists(),
          f"marker={marker.exists()}")
    check(f"{name}: the database is encrypted after recovery",
          header(db) == "ENCRYPTED", header(db))
    outcome = {}
    try:
        outcome = json.loads(outcome_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    check(f"{name}: the recorded outcome is a success",
          outcome.get("converted") is True and not outcome.get("deferred"),
          json.dumps(outcome, ensure_ascii=True))
    check(f"{name}: the recovered database is readable with the key",
          readable_with_key(db, name), f"db={header(db)}")
    if name == "after-swap":
        # U4's feared state: "the swap landed while stale plaintext sidecars survived".
        # Measured: at the crash there are NO sidecars at all -- the mandatory pre-swap
        # checkpoint (adopt_converted_database step 2) truncates the WAL and closing the
        # checkpoint connection removes the files, so the window the design worried
        # about cannot contain a stale WAL in this path. The sidecars seen AFTER the
        # recovery boot belong to that boot's own encrypted connection (we force-kill
        # it, so its WAL is not checkpointed); they are recorded, not called stale.
        print(f"    after-swap post-recovery sidecars (own WAL of the killed Core): "
              f"{json.dumps(sidecars(db))}")


def main() -> int:
    # P-378: this script spawns children, and on this machine
    # `tempfile.gettempdir()` resolves to `core/` (measured) -- the child inherits
    # TEMP/TMP, so the redirect has to happen before anything is created or spawned.
    # P-379: `or_force` also covers the case the probing pin cannot -- it returns None
    # when every candidate base refuses the probe write, and that used to be read here
    # as "proceed".
    from sora.scratch import pin_scratch_root_or_force

    pin_scratch_root_or_force()
    try:
        import sqlcipher3  # noqa: F401
    except Exception:  # noqa: BLE001 - any import failure means "not available"
        print("CONVERSION_CRASH_WINDOWS_SKIPPED: sqlcipher3 is not installed")
        return 0

    sys.path.insert(0, str(REPO / "core" / "src"))
    shutil.rmtree(ROOT, ignore_errors=True)
    ROOT.mkdir(parents=True, exist_ok=True)
    for name in WINDOWS:
        print(f"\n== window: {name} ==")
        run_window(name)
    try:
        shutil.rmtree(ROOT, ignore_errors=True)
    except OSError:
        pass

    bad = [c for c in CHECKS if not c[1]]
    print()
    if bad:
        print("CONVERSION_CRASH_WINDOWS_FAILED:")
        for name, _ok, detail in bad:
            print(f"  - {name} [{detail}]")
        return 1
    print("CONVERSION_CRASH_WINDOWS_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
