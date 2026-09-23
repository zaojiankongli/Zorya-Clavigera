from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sora import __version__
from sora.config import AppPaths
from sora.continuity.lineage import open_db_read_only
from sora.store.db import MIGRATION_IDS

ALL_MIGRATIONS = list(MIGRATION_IDS)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_lineage(conn: sqlite3.Connection) -> dict[str, str] | None:
    try:
        rows = conn.execute(
            "SELECT key, value FROM app_meta WHERE key LIKE 'lineage.%'"
        ).fetchall()
    except sqlite3.Error:
        return None
    if not rows:
        return None
    return {str(k).removeprefix("lineage."): str(v) for k, v in rows}


def _newer_content_than(paths: AppPaths, threshold: str) -> dict[str, Any] | None:
    """Detect content in the live db newer than the backup being restored.

    Returns None when the db is absent/unreadable or nothing is newer.
    Restoring an old backup must not silently overwrite newer data (spec §12).
    Uses query_only instead of a read-only URI: a read-only URI connection
    cannot open a live WAL database (the -shm needs writer access).
    """
    if not paths.db_path.exists():
        return None
    conn = sqlite3.connect(str(paths.db_path))
    conn.execute("PRAGMA query_only=ON")
    # messages carries created_at; events carries occurred_at
    queries = (
        ("messages", "created_at"),
        ("events", "occurred_at"),
    )
    try:
        newer: dict[str, int] = {}
        for table, col in queries:
            n = conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE {col} > :t",  # noqa: S608
                {"t": threshold},
            ).fetchone()[0]
            if int(n) > 0:
                newer[table] = int(n)
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    return newer or None


# Serialises name allocation for timestamped directories and backup ids.
#
# A plain "check whether the name exists, then create it" loop is a check-then-act
# race. It was measurable: 32 concurrent create_backup calls (the IPC handler runs
# them in a worker thread since round 22) produced only 9 files, because several
# threads picked the same name and overwrote each other. The lock makes allocation
# atomic within the process, which is the only writer of this directory.
_NAME_ALLOCATION_LOCK = threading.Lock()


def _unique_timestamped_dir(paths: AppPaths, prefix: str, now: datetime) -> Path:
    """A ``<prefix>-<utc second>`` directory that does not already exist.

    The name is the UTC second, so two operations in the same second used to share
    a directory and the second silently overwrote the first. Measured twice:

    * five rapid create_backup calls produced ONE file, and the earlier backup
      stopped being addressable by its own id;
    * two restores in the same second shared ONE rollback pack, so the user could
      not roll back past the second restore.

    A zero-padded suffix is appended without a separator: a plain "-1" would sort
    BEFORE the base name in a reverse sort (the base is a prefix of it), which
    would put the newest entry last in the newest-first listings.

    The caller must create the returned directory while holding
    ``_NAME_ALLOCATION_LOCK``, or use :func:`_reserve_timestamped_dir`, otherwise
    two threads can still be handed the same name.
    """
    base = now.strftime("%Y%m%dT%H%M%SZ")
    candidate = f"{prefix}-{base}"
    suffix = 1
    while (paths.backups / candidate).exists():
        candidate = f"{prefix}-{base}{suffix:04d}"
        suffix += 1
    return paths.backups / candidate


def _reserve_timestamped_dir(paths: AppPaths, prefix: str, now: datetime) -> Path:
    """Allocate and create a unique directory atomically.

    Holding the lock across the existence check and the mkdir is what removes the
    race; the two steps cannot be separated.
    """
    paths.backups.mkdir(parents=True, exist_ok=True)
    with _NAME_ALLOCATION_LOCK:
        target = _unique_timestamped_dir(paths, prefix, now)
        target.mkdir(parents=True, exist_ok=False)
    return target


def _reserve_backup_name(paths: AppPaths, now: datetime) -> str:
    """Allocate a unique backup id and create its manifest placeholder atomically.

    The placeholder is what makes the allocation atomic: another thread sees the
    file and picks the next suffix. Without it, 32 concurrent backups produced only
    9 files (measured) because several threads were handed the same id.

    The placeholder is overwritten with the real manifest once the copy finishes.
    """
    base = now.strftime("%Y%m%dT%H%M%SZ")
    paths.backups.mkdir(parents=True, exist_ok=True)
    with _NAME_ALLOCATION_LOCK:
        candidate = base
        suffix = 1
        while True:
            db_path = paths.backups / f"state-{candidate}.db"
            man_path = paths.backups / f"state-{candidate}.manifest.json"
            if not db_path.exists() and not man_path.exists():
                try:
                    man_path.write_text("", encoding="utf-8")
                except OSError:
                    suffix += 1
                    candidate = f"{base}{suffix:04d}"
                    continue
                return candidate
            candidate = f"{base}{suffix:04d}"
            suffix += 1


def create_backup(paths: AppPaths) -> dict[str, Any]:
    """Consistent SQLite backup via backup API (not a raw file copy)."""
    paths.backups.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    ts = _reserve_backup_name(paths, now)
    db_name = f"state-{ts}.db"
    dest = paths.backups / db_name
    src = sqlite3.connect(str(paths.db_path))
    try:
        lineage = _read_lineage(src)
        out = sqlite3.connect(str(dest))
        try:
            src.backup(out)
        finally:
            out.close()
    finally:
        src.close()
    digest = _sha256(dest)
    manifest = {
        "backup_id": ts,
        "created_at": now.isoformat(),
        "core_version": __version__,
        "database_file": db_name,
        "database_hash": digest,
        "data_dir": str(paths.data),
        "note": "vault.json not included; DPAPI wraps stay machine-local",
        "migrations_expected": ALL_MIGRATIONS,
        "lineage": lineage,
    }
    man_path = paths.backups / f"state-{ts}.manifest.json"
    man_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {
        "backup_id": ts,
        "database_path": str(dest),
        "manifest_path": str(man_path),
        "database_hash": digest,
    }


# Backups are never pruned automatically, so the directory grows without bound.
# list_backups read and parsed every manifest: measured 1.67 ms at 10 backups and
# 79.30 ms at 1000, growing linearly, and the settings panel renders every entry.
# The list is bounded to the newest entries, which is what a user picks from.
DEFAULT_BACKUP_LIST_LIMIT = 50


def list_backups(paths: AppPaths, limit: int = DEFAULT_BACKUP_LIST_LIMIT) -> list[dict[str, Any]]:
    """Newest-first manifests, at most ``limit`` of them.

    Manifests are named ``state-<UTC timestamp>.manifest.json``, so a reverse
    lexicographic sort is newest-first and the newest ``limit`` files can be
    taken without reading the rest. ``backup_id`` is parsed from the manifest
    rather than inferred from the filename, so it stays authoritative.
    """
    if not paths.backups.exists():
        return []
    try:
        bounded = max(1, min(500, int(limit)))
    except (TypeError, ValueError, OverflowError):
        bounded = DEFAULT_BACKUP_LIST_LIMIT
    names = sorted(paths.backups.glob("*.manifest.json"), reverse=True)[:bounded]
    out = []
    for man in names:
        try:
            data = json.loads(man.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        out.append(data)
    return out


def verify_backup(paths: AppPaths, backup_id: str) -> dict[str, Any]:
    man_path = paths.backups / f"state-{backup_id}.manifest.json"
    if not man_path.exists():
        return {"ok": False, "error": "manifest missing"}
    manifest = json.loads(man_path.read_text(encoding="utf-8"))
    db_path = paths.backups / manifest["database_file"]
    if not db_path.exists():
        return {"ok": False, "error": "database missing"}
    digest = _sha256(db_path)
    return {
        "ok": digest == manifest.get("database_hash"),
        "database_hash": digest,
        "expected": manifest.get("database_hash"),
        "core_version": manifest.get("core_version"),
    }


PENDING_RESTORE_FILE = "pending-restore.json"


def stage_restore(
    paths: AppPaths, backup_id: str, *, confirm_overwrite: bool = False
) -> dict[str, Any]:
    """Queue a Replace Restore; it is applied on next core start (before the engine opens).

    Refuses to silently overwrite newer content: when the live db has rows newer
    than the backup, the caller must pass confirm_overwrite=True (user decision).
    """
    v = verify_backup(paths, backup_id)
    if not v.get("ok"):
        return {"staged": False, "error": "backup verification failed", "verify": v}
    manifest = json.loads(
        (paths.backups / f"state-{backup_id}.manifest.json").read_text(encoding="utf-8")
    )
    created_at = str(manifest.get("created_at", ""))
    newer = _newer_content_than(paths, created_at)
    if newer and not confirm_overwrite:
        return {
            "staged": False,
            "requires_confirmation": True,
            "newer_content": newer,
            "error": "live data newer than backup; explicit confirmation required",
        }
    payload = {
        "backup_id": backup_id,
        "staged_at": datetime.now(UTC).isoformat(),
        "confirm_overwrite": confirm_overwrite,
    }
    (paths.backups / PENDING_RESTORE_FILE).write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8"
    )
    return {
        "staged": True,
        "backup_id": backup_id,
        "restart_required": True,
        "confirm_overwrite": confirm_overwrite,
    }


def restore_backup(paths: AppPaths, backup_id: str) -> dict[str, Any]:
    """Replace Restore (spec §4): swap state.db with the backup after archiving a rollback pack.

    File-level operation; must run while no engine holds the db (apply_pending_restore
    runs it before create_engine in open_store).

    Order matters: the replacement is built from the backup first, so a failure
    while reading the backup leaves the live db untouched.
    """
    v = verify_backup(paths, backup_id)
    if not v.get("ok"):
        return {"restored": False, "error": "backup verification failed", "verify": v}
    manifest = json.loads(
        (paths.backups / f"state-{backup_id}.manifest.json").read_text(encoding="utf-8")
    )
    src_db = paths.backups / manifest["database_file"]

    # 1) build the replacement from the verified backup
    tmp = paths.data / (paths.db_path.name + f".restore-{backup_id}.tmp")
    conn = sqlite3.connect(str(src_db))
    try:
        out = sqlite3.connect(str(tmp))
        try:
            conn.backup(out)
        finally:
            out.close()
    finally:
        conn.close()

    # 2) archive the live db (incl. WAL/SHM) as a rollback pack
    rollback_dir: Path | None = None
    if paths.db_path.exists():
        # A rollback pack is the user's only way back after a restore, so two
        # restores in the same second must not share one.
        rollback_dir = _reserve_timestamped_dir(paths, "rollback", datetime.now(UTC))
        for suffix in ("", "-wal", "-shm"):
            f = Path(str(paths.db_path) + suffix)
            if f.exists():
                shutil.move(str(f), rollback_dir / f.name)
        rollback_manifest = {
            "archived_at": datetime.now(UTC).isoformat(),
            "reason": f"pre-restore archive for backup {backup_id}",
            "database_hash": _sha256(rollback_dir / paths.db_path.name),
        }
        (rollback_dir / "rollback.manifest.json").write_text(
            json.dumps(rollback_manifest, indent=2) + "\n", encoding="utf-8"
        )

    # 3) swap in; stale WAL/SHM of the old db would corrupt the restored file
    for suffix in ("-wal", "-shm"):
        f = Path(str(paths.db_path) + suffix)
        if f.exists():
            f.unlink()
    tmp.replace(paths.db_path)

    _rotate_writer_epoch_after_restore(paths, backup_id)
    return {
        "restored": True,
        "backup_id": backup_id,
        "rollback_dir": str(rollback_dir) if rollback_dir else None,
        "manifest_created_at": manifest.get("created_at"),
    }


def _rotate_writer_epoch_after_restore(paths: AppPaths, backup_id: str) -> None:
    """Bump writer_epoch in the restored db so an old copy is detectably stale (spec §5)."""
    conn = sqlite3.connect(str(paths.db_path))
    try:
        has_meta = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='app_meta'"
        ).fetchone()[0]
        if not has_meta:
            return
        row = conn.execute(
            "SELECT value FROM app_meta WHERE key = 'lineage.writer_epoch'"
        ).fetchone()
        if row is None:
            return
        epoch = int(row[0] or "0") + 1
        conn.execute(
            "UPDATE app_meta SET value = :v WHERE key = 'lineage.writer_epoch'",
            {"v": str(epoch)},
        )
        history_row = conn.execute(
            "SELECT value FROM app_meta WHERE key = 'lineage.history'"
        ).fetchone()
        history: list[dict[str, Any]] = []
        if history_row is not None:
            try:
                history = json.loads(history_row[0])
            except json.JSONDecodeError:
                history = []
        history.append(
            {
                "kind": "restore",
                "at": datetime.now(UTC).isoformat(),
                "backup_id": backup_id,
                "new_writer_epoch": epoch,
            }
        )
        conn.execute(
            "INSERT INTO app_meta (key, value) VALUES ('lineage.history', :v) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            {"v": json.dumps(history, ensure_ascii=False)},
        )
        conn.commit()
    finally:
        conn.close()


def apply_pending_restore(paths: AppPaths) -> dict[str, Any] | None:
    """Apply a staged restore before the engine opens; returns None when nothing pending.

    The marker is always consumed: a failing restore must not brick every future
    start, the caller logs the failure and the live db stays untouched.
    """
    p = paths.backups / PENDING_RESTORE_FILE
    if not p.exists():
        return None
    request: dict[str, Any] = {}
    try:
        request = json.loads(p.read_text(encoding="utf-8"))
        result = restore_backup(paths, str(request.get("backup_id", "")))
    except (json.JSONDecodeError, OSError, sqlite3.Error) as exc:
        result = {"restored": False, "error": f"pending restore failed: {exc}"}
    finally:
        p.unlink(missing_ok=True)
    return {"request": request, "result": result}


def open_backup_read_only(paths: AppPaths, backup_id: str) -> dict[str, Any]:
    """Clone-for-Inspection (spec §4): summary from a backup db via read-only URI.

    No writes anywhere; returns counts and lineage identity for review UIs.
    """
    man_path = paths.backups / f"state-{backup_id}.manifest.json"
    if not man_path.exists():
        return {"ok": False, "error": "manifest missing"}
    manifest = json.loads(man_path.read_text(encoding="utf-8"))
    db_path = paths.backups / manifest["database_file"]
    if not db_path.exists():
        return {"ok": False, "error": "database missing"}
    v = verify_backup(paths, backup_id)
    conn = open_db_read_only(db_path)
    try:
        try:
            counts = {
                "messages": int(conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]),
                "events": int(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]),
                "episodes": int(conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]),
                "assertions": int(conn.execute("SELECT COUNT(*) FROM assertions").fetchone()[0]),
            }
            lineage = _read_lineage(conn)
            migrations = [
                str(r[0])
                for r in conn.execute("SELECT id FROM schema_migrations ORDER BY id").fetchall()
            ]
        except sqlite3.Error as exc:
            # a backup from a divergent schema must surface as data, not kill the WS
            return {"ok": False, "error": f"backup unreadable: {exc}"}
    finally:
        conn.close()
    return {
        "ok": True,
        "backup_id": backup_id,
        "read_only": True,
        "hash_ok": v.get("ok"),
        "created_at": manifest.get("created_at"),
        "counts": counts,
        "migrations": migrations,
        "lineage": lineage,
    }
