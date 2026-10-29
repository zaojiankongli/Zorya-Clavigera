"""Measure what the conversion rollback archive actually is (P-02 evidence).

Run: uv run python scripts/probe_conversion_rollback_archive.py

WHY THIS EXISTS
---------------
`privacy-vault-conversion-design-20261019.md` §5 R5 / §7 U11 record a product concern
from reading code: after a successful plaintext -> encrypted conversion, the adoption
path leaves a **plaintext whole-database copy** at
`backups/conversion-rollback/<db name>`, unprotected by the vault, overwritten on every
attempt. The probe first measured that state (1,015,808 B, 237 tables readable without a
key) so the decision would not rest on reading code.

P-02 decision (2026-10-19): that copy now lives only as long as the swap needs it --
deleted right after a successful swap, and swept on the next start if a crash left it
(see `conversion-rollback-archive-removal-20261019.md`). This probe is kept so the new
answer stays measurable: `archive_exists: False` is now the expected reading, and any
future change that brings a plaintext copy back turns it True again.

What it records:
  1. after a real conversion, does the archive exist?
  2. is it PLAINTEXT (SQLite header + openable without a key)?
  3. is it a whole database (sqlite_master is readable)?
  4. is the path a single fixed file (so a later attempt overwrites it)?
  5. does the shell mention it anywhere? (0 mentions = the user is not told)

Exit 0 regardless of whether the archive exists: this is a measurement, not a gate. The
marker names the finding; after the P-02 decision the expected finding is `False`.
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

REPO = pathlib.Path(__file__).resolve().parents[2]
ROOT = REPO / "dist" / "_rollback_archive_probe"
KEY = "rollback-archive-probe-key-0123456789"
READY_TIMEOUT_S = 120


def header(path: pathlib.Path) -> str:
    if not path.exists():
        return "MISSING"
    return "PLAINTEXT" if path.read_bytes()[:16].startswith(b"SQLite format 3") else "ENCRYPTED"


def prepare(data_dir: pathlib.Path) -> None:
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


def boot_until_ready(data_dir: pathlib.Path) -> list[str]:
    env = {k: v for k, v in os.environ.items() if k != "SORA_CONVERSION_CRASH_AT"}
    env["SORA_DB_KEY"] = KEY
    env["SORA_PACING"] = "off"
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
    lines: list[str] = []
    deadline = time.monotonic() + READY_TIMEOUT_S
    try:
        while time.monotonic() < deadline:
            line = proc.stdout.readline() if proc.stdout is not None else ""
            if not line:
                break
            lines.append(line)
            if "SORA_CORE_READY" in "".join(lines):
                break
    finally:
        proc.kill()
        try:
            proc.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            pass
    return lines


def open_plaintext(path: pathlib.Path) -> int | None:
    """Number of sqlite_master rows readable WITHOUT a key; None when unreadable."""
    try:
        import sqlite3

        con = sqlite3.connect(path)
        try:
            rows = con.execute("SELECT count(*) FROM sqlite_master").fetchone()
            return int(rows[0]) if rows else None
        finally:
            con.close()
    except Exception:  # noqa: BLE001 - unreadable is a finding
        return None


def main() -> int:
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
    data_dir = ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    from sora.config import resolve_paths

    paths = resolve_paths(data_dir=data_dir, cache_dir=ROOT / "cache")
    prepare(data_dir)
    marker_present = (paths.backups / "pending-conversion.json").exists()
    print(f"prepared: db={header(paths.db_path)} marker={marker_present}")

    lines = boot_until_ready(data_dir)
    ready = any("SORA_CORE_READY" in line for line in lines)
    archive = paths.backups / "conversion-rollback" / paths.db_path.name
    archive_dir_files = len(list(archive.parent.glob("*"))) if archive.parent.exists() else 0
    findings = {
        "recovery_boot_ready": ready,
        "converted_db": header(paths.db_path),
        "marker_consumed": not (paths.backups / "pending-conversion.json").exists(),
        "archive_path": str(archive.relative_to(ROOT)),
        "archive_exists": archive.exists(),
        "archive_header": header(archive),
        "archive_bytes": archive.stat().st_size if archive.exists() else None,
        "archive_sqlite_tables_without_key": open_plaintext(archive) if archive.exists() else None,
        "archive_file_count_in_dir": archive_dir_files,
        "single_fixed_archive_name": archive.name == paths.db_path.name,
        "shell_mentions_archive": any(
            "conversion-rollback" in p.read_text(encoding="utf-8", errors="replace")
            for p in (REPO / "shell" / "src").rglob("*")
            if p.is_file() and p.suffix in {".ts", ".vue", ".mjs"}
        ),
    }
    print(json.dumps(findings, ensure_ascii=True, indent=2))
    leaked = (
        findings["archive_exists"]
        and findings["archive_header"] == "PLAINTEXT"
        and (findings["archive_sqlite_tables_without_key"] or 0) > 0
    )
    print()
    print(f"VERDICT: {'PLAINTEXT_WHOLE_DB_ARCHIVE' if leaked else 'NOT_A_PLAINTEXT_WHOLE_DB'}")
    print(f"USER_IS_TOLD: {'yes' if findings['shell_mentions_archive'] else 'no'}")
    print("CONVERSION_ROLLBACK_ARCHIVE_MEASURED")
    shutil.rmtree(ROOT, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
