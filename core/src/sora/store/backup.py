from __future__ import annotations

import hashlib
import json
import logging
import shutil
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sora import __version__
from sora.config import AppPaths
from sora.continuity.lineage import open_db_read_only
from sora.store.db import MIGRATION_IDS, _db_key

ALL_MIGRATIONS = list(MIGRATION_IDS)

logger = logging.getLogger(__name__)


def _connect(db_path: Path, *, encrypted: bool | None = None) -> sqlite3.Connection:
    """Open ``db_path`` with the runtime page key, if there is one.

    Every connection in this module used to be a bare ``sqlite3.connect``. That
    was fine while the database was always plaintext, but §11.6 made page-level
    encryption real: with a vault open (or ``SORA_DB_KEY`` set) the live file is
    SQLCipher-encrypted, and a keyless ``sqlite3.connect`` answers
    ``file is not a database``. Backups -- and, worse, the *restore* path that
    opens the live database to archive a rollback pack -- failed outright.

    The key comes from the same single source the engine uses
    (:func:`sora.store.db._db_key`), so "back up what the engine can read" holds
    by construction rather than by keeping two key lookups in sync.

    Opening *encrypted* is what keeps the backup encrypted: reading through a
    decrypted connection and writing a plain file would hand anyone with the
    backups directory a readable copy of a vault-protected database.

    The key is applied only when the file is actually encrypted. A page key can
    be resolvable while the live file is still plaintext -- the vault is created
    and unlocked *after* ``create_engine`` already opened its plaintext
    connections, and nothing re-encrypts an existing database (the engine's own
    docstring promises "unset keeps the historical plaintext path so existing
    installs are untouched"). Handing a key to a plaintext file made SQLCipher
    answer ``file is not a database``, so ``backup.create`` failed for every user
    who had just created a vault, even though the engine was reading that same
    file happily. The header, not the resolver, decides.

    ``encrypted`` overrides that probe for a destination that does not exist yet
    (see ``create_backup``): there the caller knows the answer and a header read
    cannot.
    """
    key = _db_key()
    if key is None:
        return sqlite3.connect(str(db_path))
    from sora.store.sqlcipher_driver import (
        build_connect_kwargs,
        driver_available,
        header_is_plaintext_sqlite,
    )

    if encrypted is None:
        encrypted = not (db_path.exists() and header_is_plaintext_sqlite(db_path))
    if not encrypted:
        # Existing plaintext database: keep the historical plaintext path.
        return sqlite3.connect(str(db_path))
    if not driver_available():
        raise RuntimeError(
            "the database key is set but the sqlcipher3 driver is not installed"
        )
    import sqlcipher3

    return sqlcipher3.connect(**build_connect_kwargs(db_path, key))


def _is_encrypted_connection(conn: sqlite3.Connection) -> bool:
    """True when ``conn`` was opened through SQLCipher (i.e. carries a page key).

    Used to hand ``create_backup``'s destination the source's encryption state.
    Read from the live connection rather than by re-deriving from the resolver,
    because the resolver is exactly what disagreed with the file in the first
    place.
    """
    try:
        return bool(conn.execute("PRAGMA cipher_version").fetchone())
    except sqlite3.Error:
        # Plain sqlite3 has no `cipher_version`; that is the plaintext answer.
        return False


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
    conn = _connect(paths.db_path)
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
    src = _connect(paths.db_path)
    try:
        lineage = _read_lineage(src)
        # The destination is opened with the same key as the source: an
        # encrypted vault's backup must stay encrypted (see `_connect`).
        #
        # `encrypted=` is passed explicitly rather than left to `_connect`'s
        # header probe: `dest` does not exist yet, so a probe would answer
        # "plaintext" for a fresh file and silently write a plaintext backup of
        # an encrypted database. The source is the only authority on whether this
        # backup is encrypted.
        out = _connect(dest, encrypted=_is_encrypted_connection(src))
        try:
            src.backup(out)
        finally:
            out.close()
    finally:
        src.close()
    digest = _sha256(dest)
    memory_db = paths.data / "memory-independent.db"
    memory_enc = Path(str(memory_db) + ".enc")
    memory_name = ""
    memory_digest = ""
    if not memory_db.exists() and memory_enc.exists():
        memory_name = f"memory-independent-{ts}.db.enc"
        memory_dest = paths.backups / memory_name
        shutil.copy2(memory_enc, memory_dest)
        memory_digest = _sha256(memory_dest)
    elif memory_db.exists():
        memory_name = f"memory-independent-{ts}.db"
        memory_dest = paths.backups / memory_name
        mem_src = _connect(memory_db)
        try:
            mem_out = _connect(
                memory_dest, encrypted=_is_encrypted_connection(mem_src)
            )
            try:
                mem_src.backup(mem_out)
            finally:
                mem_out.close()
        finally:
            mem_src.close()
        memory_digest = _sha256(memory_dest)
    manifest = {
        "backup_id": ts,
        "created_at": now.isoformat(),
        "core_version": __version__,
        "database_file": db_name,
        "database_hash": digest,
        "memory_database_file": memory_name or None,
        "memory_database_hash": memory_digest or None,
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
    memory_ok = True
    memory_file = manifest.get("memory_database_file")
    if memory_file:
        memory_path = paths.backups / str(memory_file)
        if not memory_path.exists():
            return {"ok": False, "error": "memory database missing"}
        memory_ok = _sha256(memory_path) == manifest.get("memory_database_hash")
    return {
        "ok": digest == manifest.get("database_hash") and memory_ok,
        "database_hash": digest,
        "expected": manifest.get("database_hash"),
        "memory_ok": memory_ok,
        "core_version": manifest.get("core_version"),
    }


PENDING_RESTORE_FILE = "pending-restore.json"

#: Marker for a staged plaintext -> encrypted conversion (11.6).
#:
#: Conversion CANNOT run while Core is up. Measured 2026-10-18: with an engine that
#: merely exists (no connection checked out) the swap SUCCEEDS and then that engine
#: is permanently broken -- ``create_engine`` decides plaintext-vs-encrypted when it
#: is built and never re-reads the header, so its next query fails with
#: "file is not a database". So the only correct wiring is this one: record the
#: request now, perform it on the next start before the engine opens, exactly like
#: ``stage_restore`` / ``apply_pending_restore``.
PENDING_CONVERSION_FILE = "pending-conversion.json"

#: Where the last conversion attempt's outcome is recorded (see
#: :func:`_record_conversion_outcome` / :func:`last_conversion_outcome`).
CONVERSION_OUTCOME_FILE = "last-conversion-outcome.json"

#: Where ``adopt_converted_database`` keeps the pre-conversion plaintext copy.
CONVERSION_ROLLBACK_DIR = "conversion-rollback"


def conversion_pending(paths: AppPaths) -> bool:
    """Whether a staged conversion is waiting for the next start.

    The shell needs this to keep the "convert" button hidden after the user has
    already clicked it: the staged state lives in a marker file on disk, not in
    the UI, so a panel that only remembers its own click re-offers the action on
    every refresh. Reading the marker -- the same file the boot path consumes --
    means the UI and the boot path can never disagree about whether something is
    staged.
    """
    return (paths.backups / PENDING_CONVERSION_FILE).exists()


def stage_conversion(paths: AppPaths, *, confirm_plaintext_expiry: bool = False) -> dict[str, Any]:
    """Queue "encrypt the live database on the next start".

    Refuses when there is nothing to do (no database, or already encrypted) rather
    than writing a marker that would fire on every start forever. Refuses for a
    convenience-mode vault too unless the caller explicitly acknowledges what it
    means: a convenience vault's key comes from DPAPI, so the converted database
    can be reopened without any password the user knows -- the encryption stops
    casual file reading, not a determined local attacker. Saying "your data is
    encrypted now" without that caveat would be a reassuring half-truth of exactly
    the kind §6.157 set out to remove.
    """
    if not paths.db_path.exists():
        return {"staged": False, "error": "no database to convert"}
    try:
        from sora.store.sqlcipher_driver import header_is_plaintext_sqlite

        if not header_is_plaintext_sqlite(paths.db_path):
            return {"staged": False, "error": "database is already encrypted"}
    except ImportError:
        return {"staged": False, "error": "encryption driver unavailable"}
    if not confirm_plaintext_expiry:
        return {
            "staged": False,
            "requires_confirmation": True,
            "error": (
                "a convenience-mode vault derives its key from the OS account, so "
                "the converted file can still be opened without a password the user "
                "knows; pass confirm_plaintext_expiry=True to accept that"
            ),
        }
    payload = {
        "staged_at": datetime.now(UTC).isoformat(),
        "confirm_plaintext_expiry": True,
    }
    (paths.backups / PENDING_CONVERSION_FILE).write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8"
    )
    return {"staged": True, "restart_required": True}


def apply_pending_conversion(paths: AppPaths, key: str | None) -> dict[str, Any] | None:
    """Perform a staged conversion before the engine opens; None when none pending.

    Must be called from the same place as :func:`apply_pending_restore` -- before
    ``create_engine`` -- because that is the only window in which replacing the
    file cannot brick a live engine.

    The marker is consumed unless the key is unavailable, which is the same
    "not yet, rather than no" rule the restore path follows: a sealed vault at
    startup is an expected condition, and consuming the marker there would
    silently discard the user's request while telling them a restart was enough.
    """
    from sora.store.sqlcipher_driver import (
        adopt_converted_database,
        convert_plaintext_to_encrypted,
        sweep_converted_leftovers,
    )

    swept = sweep_converted_leftovers(paths.data, paths.db_path.name + ".enc-candidate*")
    marker = paths.backups / PENDING_CONVERSION_FILE
    if not marker.exists():
        return {"request": {}, "result": None, "cleaned": swept} if swept else None

    request: dict[str, Any] = {}
    try:
        request = json.loads(marker.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        # A damaged marker is NOT a request. Treating it as one (an empty dict that
        # still fell through to the conversion below) would perform a destructive
        # file swap on the strength of a corrupt file -- caught by
        # test_a_corrupt_marker_does_not_block_the_start, which saw the database
        # converted from "{not json". Drop it and do nothing: the live database is
        # left byte-identical and the next start is unaffected.
        marker.unlink(missing_ok=True)
        return {
            "request": {},
            "result": {
                "converted": False,
                "error": f"ignored unreadable conversion marker: {type(exc).__name__}",
            },
            "cleaned": swept,
            "deferred": False,
        }
    if not isinstance(request, dict) or not request.get("confirm_plaintext_expiry"):
        # A well-formed but unacknowledged marker is not an instruction either; the
        # caller must have accepted what convenience-mode encryption does and does
        # not protect (stage_conversion enforces the same thing on the way in).
        marker.unlink(missing_ok=True)
        return {
            "request": request if isinstance(request, dict) else {},
            "result": {
                "converted": False,
                "error": "marker lacks confirm_plaintext_expiry; refusing to convert",
            },
            "cleaned": swept,
            "deferred": False,
        }

    if not key:
        # No key yet at boot. Keep the marker -- the request was made deliberately.
        #
        # Measured 2026-10-18 with a REAL double boot: a privacy-vault install never
        # satisfies this. `_db_key()` only sees a vault-derived key after
        # VaultService registers its resolver, and app.py constructs VaultService
        # AFTER this function runs -- so a staged conversion on a sealed-vault
        # install defers on every boot, forever, while the UI keeps promising
        # "next start". Recording the reason is what lets the surface stop
        # repeating that promise when it cannot be kept.
        deferred_result = {
            "converted": False,
            "deferred": True,
            "error": "no database key available at startup (the vault is sealed)",
        }
        _record_conversion_outcome(paths, deferred_result)
        return {
            "request": request,
            "result": deferred_result,
            "cleaned": swept,
            "deferred": True,
        }

    candidate = paths.data / (paths.db_path.name + ".enc-candidate")

    # A crash between the swap and the marker unlink leaves the database ENCRYPTED
    # with the marker still on disk (measured 2026-10-18). Re-running the normal
    # path then hits convert_plaintext_to_encrypted's own guard ("source is not a
    # plaintext database") and would report the conversion as FAILED -- while the
    # file is already encrypted and fully readable. A user following that message
    # would retry a conversion that already succeeded, so the window is closed
    # here: if the live database is already encrypted, the staged request's goal
    # is met and it is reported as done, not as broken.
    #
    # "Not plaintext" alone is NOT enough to claim that: a corrupt or foreign file
    # also fails the plaintext check, and calling it "already encrypted" would
    # report success over a database nobody can read. Require the key to actually
    # open it -- the same proof the adoption path demands.
    from sora.store.crash_hook import maybe_crash
    from sora.store.sqlcipher_driver import (
        header_is_plaintext_sqlite,
        plaintext_conversion_is_readable,
    )

    if (
        paths.db_path.exists()
        and not header_is_plaintext_sqlite(paths.db_path)
        and plaintext_conversion_is_readable(paths.db_path, key, "sqlite_master")
    ):
        already = {
            "converted": True,
            "already_encrypted": True,
            "note": "the database was already encrypted; the staged request is satisfied",
        }
        marker.unlink(missing_ok=True)
        already["rollback_archives_removed"] = sweep_conversion_rollback_archive(paths, key)
        _record_conversion_outcome(paths, already)
        return {"request": request, "result": already, "cleaned": swept, "deferred": False}

    result: dict[str, Any]
    try:
        convert_plaintext_to_encrypted(paths.db_path, candidate, key)
        # Test-only crash window (design §4.4 row 1): the candidate exists, the live
        # database is untouched. Recovery must simply re-run the conversion.
        maybe_crash("before-swap")
        # The engine has NOT been created yet at this point in startup, so it is
        # truthful to tell the adoption there is none.
        adopted = adopt_converted_database(
            paths.db_path,
            candidate,
            key,
            "app_meta",
            rollback_dir=paths.backups / "conversion-rollback",
            caller_has_no_engine=True,
        )
        result = {"converted": adopted.get("adopted", False), **adopted}
        # Test-only crash window (design §4.4 row 2): the live file is encrypted and
        # the marker is still here. Recovery must take the "already encrypted, proof
        # required" branch below instead of reporting the conversion as failed.
        maybe_crash("after-adopt")
    except Exception as exc:  # noqa: BLE001 - a staged job must not brick the start
        result = {"converted": False, "error": f"conversion failed: {exc}"}
        candidate.unlink(missing_ok=True)

    marker.unlink(missing_ok=True)
    if result.get("converted"):
        result["rollback_archives_removed"] = sweep_conversion_rollback_archive(paths, key)
    _record_conversion_outcome(paths, result)
    return {"request": request, "result": result, "cleaned": swept, "deferred": False}




def sweep_conversion_rollback_archive(paths: AppPaths, key: str | None) -> list[str]:
    """Delete the plaintext rollback archive once the conversion has landed.

    P-02 decision (2026-10-19). The archive exists so the swap can be undone; a
    plaintext whole-database copy that survives the swap voids exactly the privacy
    the conversion was asked for. The in-process path deletes it right after the
    swap (``sqlcipher_driver.adopt_converted_database``), so this sweep only
    handles the two windows it cannot: a process killed between the swap and that
    delete, and an archive left behind by an older build.

    It only acts when the live database is ENCRYPTED and the key opens it -- the
    only state in which the plaintext copy is provably unnecessary. A plaintext
    live database means the conversion has not landed, and the copy is the way back
    from a failed attempt, so it is left alone.

    Best-effort like the other sweeps: a file that cannot be deleted must not stop
    the start, and one failure must not stop the others (same reasoning as
    ``sweep_converted_leftovers``). Returns the names removed.
    """
    removed: list[str] = []
    directory = paths.backups / CONVERSION_ROLLBACK_DIR
    if not directory.is_dir():
        return removed
    from sora.store.sqlcipher_driver import (
        header_is_plaintext_sqlite,
        plaintext_conversion_is_readable,
    )

    if not paths.db_path.exists() or header_is_plaintext_sqlite(paths.db_path):
        return removed
    if not key or not plaintext_conversion_is_readable(paths.db_path, key, "sqlite_master"):
        return removed
    for leftover in sorted(directory.iterdir()):
        if not leftover.is_file():
            continue
        try:
            leftover.unlink()
        except OSError:
            # 这份残留是明文库的一份拷贝：删不掉是隐私问题，不能只是跳过。
            logger.warning(
                "plaintext rollback archive leftover not removed: %s", leftover.name, exc_info=True
            )
            continue
        removed.append(leftover.name)
    if removed:
        logger.info("removed the plaintext conversion rollback archive: %s", removed)
    return removed

def _record_conversion_outcome(paths: AppPaths, result: dict[str, Any]) -> None:
    """Persist the last conversion attempt's outcome where the shell can read it.

    The boot log scrolls away and most users never see it, so a failed conversion
    currently looks like "I clicked the button, restarted, and nothing happened" --
    the button quietly returns (the marker is consumed either way) with no
    explanation. Writing a small outcome file gives the status surface something
    honest to show. Best-effort by design: this runs before the engine opens, and a
    failure to record the outcome must not turn a failed conversion into a failed
    start.
    """
    outcome = {
        "at": datetime.now(UTC).isoformat(),
        "converted": bool(result.get("converted")),
        "error": result.get("error"),
        # Deferred is not the same as failed: the request is still queued and may
        # land when a key exists. The shell needs the distinction to avoid telling
        # the user "it failed" when nothing has been attempted yet.
        "deferred": bool(result.get("deferred")),
    }
    try:
        (paths.backups / CONVERSION_OUTCOME_FILE).write_text(
            json.dumps(outcome, indent=2) + "\n", encoding="utf-8"
        )
    except OSError:
        # 这份文件是「上次转换到底怎么了」的唯一说明；写不进去，用户就只剩
        # 「点了按钮、重启、什么都没发生」。启动不因此失败，但这条要留痕。
        logger.warning("conversion outcome not recorded", exc_info=True)


def last_conversion_outcome(paths: AppPaths) -> dict[str, Any] | None:
    """The recorded outcome of the last conversion attempt, or None."""
    try:
        payload = json.loads(
            (paths.backups / CONVERSION_OUTCOME_FILE).read_text(encoding="utf-8")
        )
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(payload, dict):
        return None
    return payload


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
    # The tmp is a FULL COPY of the database, so it must not outlive a failed
    # restore. Everything between its construction and the swap runs inside the
    # try, and the finally removes it on every exit: after a success replace()
    # has already consumed it (missing_ok makes the unlink a no-op), after a
    # failure it is cleaned up here. A kill -9 reaches neither half -- that case
    # is swept on the next start by apply_pending_restore. A leftover
    # state.db.restore-*.tmp is a whole database the user cannot identify and
    # dare not delete.
    try:
        conn = _connect(src_db)
        try:
            # The tmp replaces the live database, so it must carry the same
            # encryption; a plaintext tmp would be swapped in as the live file.
            # Taken from the source connection rather than probed, because `tmp`
            # does not exist yet and a fresh file always probes as plaintext.
            out = _connect(tmp, encrypted=_is_encrypted_connection(conn))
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
    finally:
        # Our own partial work, and nothing else: the live db, the backup and
        # any rollback pack are the user's data and stay untouched.
        tmp.unlink(missing_ok=True)

    memory_file = manifest.get("memory_database_file")
    memory_note: str | None = None
    if memory_file:
        memory_src = paths.backups / str(memory_file)
        memory_live = paths.data / "memory-independent.db"
        memory_enc = Path(str(memory_live) + ".enc")
        if memory_live.exists() and rollback_dir is not None:
            shutil.move(str(memory_live), str(rollback_dir / memory_live.name))
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(memory_live) + suffix)
            if sidecar.exists():
                sidecar.unlink()
        if str(memory_file).endswith(".enc"):
            memory_live.unlink(missing_ok=True)
            shutil.copy2(memory_src, memory_enc)
            memory_enc.touch()
        else:
            mem_conn = _connect(memory_src)
            try:
                mem_out = _connect(
                    memory_live, encrypted=_is_encrypted_connection(mem_conn)
                )
                try:
                    mem_conn.backup(mem_out)
                finally:
                    mem_out.close()
            finally:
                mem_conn.close()

    # 数据已经换好了：epoch 是账面上的事，它失败不该把「还原成功」说成失败——
    # 那会让用户重试一个已经完成的还原，而他的旧库已经被归档成 rollback。
    epoch_note: str | None = None
    try:
        _rotate_writer_epoch_after_restore(paths, backup_id)
    except Exception:  # noqa: BLE001 - 换库已落定，账这一步失败只降级为提示
        logger.warning("writer epoch could not be rotated after restore", exc_info=True)
        epoch_note = "writer epoch not rotated; an old copy may still look current"
    return {
        "restored": True,
        "backup_id": backup_id,
        "rollback_dir": str(rollback_dir) if rollback_dir else None,
        "manifest_created_at": manifest.get("created_at"),
        "epoch_rotated": epoch_note is None,
        "memory_restored": memory_file is not None,
        "memory_warning": memory_note,
        "warning": epoch_note,
    }


def _rotate_writer_epoch_after_restore(paths: AppPaths, backup_id: str) -> None:
    """Bump writer_epoch in the restored db so an old copy is detectably stale (spec §5)."""
    conn = _connect(paths.db_path)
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


# Only the shape this module creates. Deliberately NOT ``state.db*``: that
# would match the live database and its WAL/SHM, which must never be swept.
_RESTORE_TMP_GLOB = "state.db.restore-*.tmp"


def sweep_restore_tmp(paths: AppPaths) -> list[str]:
    """Remove orphaned restore temporaries; returns the names removed.

    A restore that was killed between building its ``.tmp`` and swapping it in
    never reaches the ``finally`` in :func:`restore_backup` -- the process died
    with the file half-made. The only thing that can clean up after a kill -9 or
    a power loss is the next start, and this runs there (before any engine opens
    the database, so no writer can be holding the file).

    Each file is removed independently and failures are swallowed: sweeping is
    best-effort housekeeping, and a file that cannot be deleted (still open,
    permissions) must not stop the start -- nor stop the other orphans from
    being removed.
    """
    swept: list[str] = []
    for leftover in sorted(paths.data.glob(_RESTORE_TMP_GLOB)):
        try:
            leftover.unlink()
        except OSError:
            logger.warning(
                "restore temp leftover not removed: %s", leftover.name, exc_info=True
            )
            continue
        swept.append(leftover.name)
    return swept


def apply_pending_restore(paths: AppPaths) -> dict[str, Any] | None:
    """Apply a staged restore before the engine opens; returns None when nothing pending.

    The marker is always consumed *unless* the vault is still sealed: a failing
    restore must not brick every future start, but a sealed vault is a
    temporary, expected condition rather than a broken backup. Consuming the
    marker there would silently discard the user's request -- they stage a
    restore, restart, and nothing ever happens (measured: `restored: False,
    error: file is not a database`, because for a privacy vault this runs
    before `startup_unlock` and the page key does not exist yet).
    Keeping the marker means the restore lands on the next start after the
    vault is open, which is what "restart required" already promised.

    Also sweeps orphaned ``state.db.restore-*.tmp`` files (see
    :func:`sweep_restore_tmp`). That runs whether or not a restore is pending,
    because a killed restore leaves no marker -- and the sweep is the only
    thing that can reach it.
    """
    swept = sweep_restore_tmp(paths)
    p = paths.backups / PENDING_RESTORE_FILE
    if not p.exists():
        # Report the sweep even with nothing pending: "启动时清扫了 N 个残留"
        # is information the operator wants, and returning None for it would
        # lose it (None already means "no staged restore").
        return {"request": {}, "result": None, "cleaned": swept} if swept else None
    request: dict[str, Any] = {}
    try:
        request = json.loads(p.read_text(encoding="utf-8"))
        result = restore_backup(paths, str(request.get("backup_id", "")))
    except (json.JSONDecodeError, OSError, sqlite3.Error) as exc:
        result = {"restored": False, "error": f"pending restore failed: {exc}"}
    # A sealed vault cannot read the encrypted live db, so a failed open is
    # "not yet", not "no". Decided *after* the attempt and from the file itself
    # (see the helper), so a vault that unlocks in between still gets its
    # restore and a genuinely broken backup still stops retrying.
    sealed = not result.get("restored") and _live_db_needs_a_key_we_do_not_have(paths)
    if not sealed:
        p.unlink(missing_ok=True)
    else:
        # Keep the marker: consuming it would silently discard the user's
        # request. "restart required" already promised this lands on a start.
        result = {
            "restored": False,
            "deferred": True,
            "error": "vault is sealed; the restore will run once it is unlocked",
        }
    return {
        "request": request,
        "result": result,
        "cleaned": swept,
        "deferred": sealed,
    }


def _live_db_needs_a_key_we_do_not_have(paths: AppPaths) -> bool:
    """True when the live db is encrypted but no page key is available right now.

    Used to tell "the vault is sealed, try again after unlock" from "this backup
    is broken, stop retrying": both surface as a failed open, and only the
    second should consume the pending-restore marker.

    Decided by the *file*, not by the vault object: a plaintext db with a sealed
    vault would otherwise be misread as a deferral, and a db that really is
    unreadable must still fail closed.
    """
    if _db_key() is not None:
        return False
    try:
        from sora.store.sqlcipher_driver import header_is_plaintext_sqlite

        if not paths.db_path.exists():
            return False
        return not header_is_plaintext_sqlite(paths.db_path)
    except Exception:
        # 探针本身坏了：判定仍是「不需要密钥」（失败的恢复不会一直重试），但那是一个
        # 有代价的决定——待恢复的标记会被消费掉，所以至少要留一条痕。
        logger.warning("backup: live database encryption probe failed", exc_info=True)
        return False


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
