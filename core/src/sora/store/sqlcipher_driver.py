"""SQLCipher connection factory for the 11.6 page-level encryption vertical.

The driver (sqlcipher3, a drop-in sqlite3 replacement) opens encrypted
databases through the documented URI ``key`` query parameter: the codec
consumes the key before any statement runs, satisfying the spec's
"key first" requirement, and key material never appears in statement text.

The factory matches what the aiosqlite SQLAlchemy dialect needs:
``aiosqlite.connect(..., factory=sqlcipher3.Connection)`` runs sqlcipher3's
Connection class inside aiosqlite's worker thread, so the whole stack
(SQLAlchemy async sessions, migrations, hot paths) works unmodified.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from sora.store.crash_hook import maybe_crash

logger = logging.getLogger(__name__)

_CONNECTION_PRAGMAS: tuple[str, ...] = (
    "PRAGMA foreign_keys=ON",
    "PRAGMA busy_timeout=5000",
    "PRAGMA journal_mode=WAL",
    "PRAGMA synchronous=NORMAL",
)


def driver_available() -> bool:
    try:
        import sqlcipher3  # noqa: F401

        return True
    except ImportError:
        return False


def build_connect_kwargs(db_path: Path, key: str) -> dict[str, object]:
    """Keyword arguments for aiosqlite.connect() opening an encrypted db."""
    import sqlcipher3

    return {
        "database": f"file:{db_path.as_posix()}?key={key}",
        "uri": True,
        "factory": sqlcipher3.Connection,
    }


def connect_kwargs_guarded(db_path: Path, key: str) -> dict[str, object]:
    """build_connect_kwargs plus the connection-level pragmas the plaintext
    path applies in the engine connect hook; for the encrypted path the
    pragmas must run per connection after open, which the same hook does —
    this helper exists so callers can assert driver presence first."""
    if not driver_available():
        raise RuntimeError("sqlcipher3 driver is not installed")
    return build_connect_kwargs(db_path, key)


def backup_encrypted_db(source_path: Path, source_key: str, dest_path: Path,
                        dest_key: str) -> list[tuple[object, ...]]:
    """Open two encrypted databases and run the driver's page-level backup.

    Returns all rows of ``backup_probe`` in the destination, proving the
    backup decrypted/re-encrypted correctly through both keys.
    """
    import sqlcipher3

    source = sqlcipher3.connect(**build_connect_kwargs(source_path, source_key))
    dest = sqlcipher3.connect(**build_connect_kwargs(dest_path, dest_key))
    try:
        source.backup(dest)
        return dest.execute("SELECT x FROM backup_probe").fetchall()
    finally:
        dest.close()
        source.close()


def header_is_plaintext_sqlite(db_path: Path) -> bool:
    """True when the file starts with the well-known plaintext SQLite magic.

    只读文件首页那 15 个字节：这个判断在十六处调用，其中好几处在启动期与每个
    连接上；把整份数据库读进内存只为看开头，库一大就是每连接一次的全量读取。
    """
    with db_path.open("rb") as stream:
        return stream.read(15) == b"SQLite format 3"


def verify_page_key(db_path: Path, key: str) -> bool:
    """True when ``key`` really decrypts this file's first page.

    U9, measured: two page-key SOURCES exist -- the vault resolver registered by
    VaultService and the documented SORA_DB_KEY override -- and the resolver wins
    silently. When the winning key is not the key the file was encrypted with,
    SQLCipher answers ``file is not a database`` from a worker thread: 36 stack
    frames that name neither the cause nor which source supplied the key
    (``probe_key_source_conflict.py`` records the shape). One connection and one
    schema read is the cheapest thing that turns that into a named condition.

    Reads only: no writes, no schema work, no checkpoint.

    Measured cost of a correct key: 140-181 ms per call on the development machine
    (median 148.8 ms), because SQLCipher derives the page key from the passphrase
    with PBKDF2 -- the same cost every new encrypted connection pays. Plaintext
    installs (the current default) never reach this path and pay nothing. Reported
    rather than avoided: the alternative (checking on the first pooled connection
    instead) lands the failure where callers cannot refuse before returning, and
    SQLAlchemy wraps exceptions raised from a connect event, losing the named type.

    The codec's three stderr lines are NOT suppressed. Measured with a logging spy:
    sqlcipher3's C extension writes them straight to file descriptor 2, bypassing
    Python logging, and redirecting fd 2 during the check would be process-global.
    The whole wrong-key boot is 4 lines with the refusal sentence LAST, so it sits
    inside the Rust supervisor's 12-line window.
    """
    import sqlcipher3

    conn = sqlcipher3.connect(**build_connect_kwargs(db_path, key))
    try:
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return True
    except Exception:  # noqa: BLE001 - wrong key and damage are indistinguishable here
        return False
    finally:
        conn.close()


def wrong_key_is_rejected(db_path: Path, wrong_key: str) -> bool:
    """Open with a wrong key; any read of the schema must raise (fail-closed)."""
    return not verify_page_key(db_path, wrong_key)


def convert_plaintext_to_encrypted(source_path: Path, dest_path: Path, key: str) -> None:
    """Write an encrypted copy of a plaintext database using ``sqlcipher_export``.

    This is the conversion §11.6 has been missing: every install today keeps
    ``state.db`` plaintext because the engine is created before the vault exists,
    and nothing re-encrypts an existing file afterwards.

    It is deliberately a *copy*, not an in-place swap. The caller decides when it
    is safe to promote ``dest_path`` over the live database, because the live
    engine holds open connections and a WAL; swapping underneath it is the
    failure mode that makes a naive fix brick an install (measured: supplying a
    key for a plaintext file gives ``file is not a database``). Keeping this
    primitive side-effect-free on the source means a conversion can be attempted,
    verified, and then adopted -- or abandoned with the original untouched.

    The export runs FROM the plaintext source INTO the attached encrypted
    target, which is the documented SQLCipher direction; getting it backwards
    produces a file whose header changed but whose contents are unreadable.

    ``dest_path`` must not already exist: the export appends into whatever the
    attached file already holds, so reusing one would mix two databases.

    WAL: the source is opened through a CONNECTION, not copied, and that matters.
    Measured 2026-10-18: with a live writer holding 300 committed rows un-
    checkpointed, copying the main file alone yielded ``no such table`` -- the
    entire schema was still in ``state.db-wal``. Opening a connection lets SQLite
    merge the WAL, so all 300 rows converted correctly. Anything that rewrites
    this to copy the file first will lose data silently.

    The produced file is self-contained (no ``-wal``/``-shm``), so a caller that
    promotes only it is sound -- the same property ``backup.py`` relies on when it
    clears sidecars before its atomic replace. A truncated target fails
    :func:`plaintext_conversion_is_readable`, so an interrupted run is detectable
    rather than silently adoptable.
    """
    if not driver_available():
        raise RuntimeError("sqlcipher3 driver is not installed")
    if dest_path.exists():
        raise FileExistsError(f"refusing to export into an existing file: {dest_path}")
    if source_path.exists() and not header_is_plaintext_sqlite(source_path):
        # Already encrypted (or not a database): exporting it would need ITS key,
        # which this function does not take. Fail loudly rather than write a
        # garbage target.
        raise ValueError(f"source is not a plaintext SQLite database: {source_path}")

    import sqlcipher3

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlcipher3.connect(str(source_path))
    try:
        conn.execute("ATTACH DATABASE ? AS encrypted KEY ?", (str(dest_path), key))
        try:
            conn.execute("SELECT sqlcipher_export('encrypted')")
        finally:
            conn.execute("DETACH DATABASE encrypted")
        conn.commit()
    finally:
        conn.close()


def plaintext_conversion_is_readable(dest_path: Path, key: str, table: str) -> bool:
    """Read one table out of a converted file with its key (proof, not a guess).

    A changed header is not a conversion; the only evidence that matters is that
    the rows are still there through the key. Returns False rather than raising so
    a caller can report "conversion produced an unreadable file" instead of
    crashing midway.
    """
    if not driver_available():
        return False
    import sqlcipher3

    conn = sqlcipher3.connect(**build_connect_kwargs(dest_path, key))
    try:
        conn.execute(f"SELECT count(*) FROM {table}").fetchone()
        return True
    except Exception:  # noqa: BLE001 - unreadable is the answer being measured
        return False
    finally:
        conn.close()


def adopt_converted_database(
    live_path: Path,
    converted_path: Path,
    key: str,
    table: str,
    *,
    rollback_dir: Path | None = None,
    caller_has_no_engine: bool,
    keep_rollback_archive: bool = False,
) -> dict[str, Any]:
    """Promote a converted copy over the live database, or leave it untouched.

    ``convert_plaintext_to_encrypted`` produces a file; this decides whether it may
    become the live one. Round 53 ended with exactly this gap recorded:
    "detectable != cleaned up" -- a truncated target failed the readability proof,
    but nothing required anyone to act on that, and nothing cleaned up a leftover.

    The sequence mirrors ``backup.py``'s restore, which is the measured-safe way to
    replace a whole database:

      1. verify the candidate through its key BEFORE touching anything. An
         unreadable candidate is deleted and the live file is left byte-identical.
      2. archive the live db (plus WAL/SHM) into ``rollback_dir`` so a wrong
         adoption is recoverable.
      3. drop the live db's stale ``-wal``/``-shm`` -- swapping in a new main file
         while an old WAL survives pairs two different databases.
      4. replace atomically with ``Path.replace``.
      5. on any failure after step 2, put the archived file back.

    The converted file itself is the staging area, so there is no separate temp to
    leak: it is either promoted (and no longer exists) or removed.

    Returns a content-free dict describing what happened; raises nothing for an
    unusable candidate, because "refused" is a normal outcome, not an error.

    ``keep_rollback_archive`` is False in production (P-02 decision, 2026-10-19):
    the archive is plaintext, so keeping it past the swap leaves a whole readable
    copy of a database the user asked to encrypt. It exists to make the swap
    reversible while it happens, and it is deleted as soon as the swap and the
    sidecar cleanup have succeeded. Passing True keeps it -- used by the tests that
    measure the archive completeness and by diagnostics; see
    docs/compose/spec/conversion-rollback-archive-removal-20261019.md.
    ``caller_has_no_engine`` must be passed as True, and it is a deliberate
    speed bump rather than a formality. Measured 2026-10-18, two engine states give
    opposite outcomes:

      * a checked-OUT connection makes ``Path.replace`` raise PermissionError --
        the swap is refused, the database is untouched, and the connection keeps
        working. Safe.
      * an engine that merely EXISTS (connections idle in the pool, or none opened
        yet) lets the replace SUCCEED -- and then the engine is permanently broken,
        because ``create_engine`` decides plaintext-vs-encrypted when it is built
        and keeps opening the file as plaintext. The next query fails with
        ``file is not a database``.

    So "nothing is reading right now" is NOT a sufficient condition; nothing may
    hold an engine at all. Since a library cannot detect that reliably, the caller
    states it, and the natural wiring becomes the ``apply_pending_restore`` shape:
    stage the conversion now, adopt it on the next start before the engine opens.
    An IPC "convert now" button cannot be correct in-process.
    """
    if not caller_has_no_engine:
        return {
            "adopted": False,
            "reason": (
                "refused: adoption requires that no engine exists; it would "
                "succeed and then break the running engine (file is not a database)"
            ),
            "rollback_dir": str(rollback_dir) if rollback_dir else None,
        }

    result: dict[str, Any] = {
        "adopted": False,
        "reason": None,
        "rollback_dir": str(rollback_dir) if rollback_dir else None,
    }

    # 1. Never touch the live database until the candidate is proven readable.
    if not converted_path.exists():
        result["reason"] = "converted file is missing"
        return result
    if not plaintext_conversion_is_readable(converted_path, key, table):
        # A half-written export lands here. Delete it so the next attempt does not
        # trip the "target already exists" guard, and so nothing can promote it by
        # accident later.
        try:
            converted_path.unlink()
            result["reason"] = "converted file unreadable; removed"
        except OSError:
            result["reason"] = "converted file unreadable; removal failed"
        return result
    if not (live_path.exists() and header_is_plaintext_sqlite(live_path)):
        # Adopting over an already-encrypted live db would need its old key, which
        # this function does not take. Refuse rather than overwrite.
        result["reason"] = "live database is not plaintext; refusing to replace"
        return result

    # 2. Archive the live database as the way back.
    import shutil as _shutil
    import sqlite3 as _sqlite3

    archived: Path | None = None
    if rollback_dir is not None:
        rollback_dir.mkdir(parents=True, exist_ok=True)
        archived = rollback_dir / live_path.name
        # Checkpoint FIRST. Measured 2026-10-18: rows committed but still sitting in
        # the -wal are not in the main file, so a plain copy archived a database
        # missing 100 of 300 rows -- and a rollback that silently loses data is
        # worse than none, because it is trusted. Folding the WAL into the main file
        # makes the single-file archive complete. Safe here because the caller has
        # certified no engine exists (the same certification the swap relies on).
        try:
            _checkpoint = _sqlite3.connect(str(live_path))
            try:
                _checkpoint.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                _checkpoint.commit()
            finally:
                _checkpoint.close()
        except _sqlite3.DatabaseError:
            # A database we cannot checkpoint is one we also cannot archive
            # faithfully; refuse rather than write a misleading rollback point.
            result["reason"] = "could not checkpoint the live database before archiving"
            return result
        _shutil.copy2(live_path, archived)
        result["rollback_dir"] = str(rollback_dir)

    try:
        # 3. Atomic within the same directory. This is the step that can fail: on
        #    Windows an open handle to the live file makes Path.replace raise
        #    PermissionError, which is the SAFE outcome -- measured 2026-10-18, a
        #    refused swap leaves the plaintext db and its committed WAL rows intact.
        converted_path.replace(live_path)
    except OSError as exc:
        # The swap is what gets refused first, so nothing has been destroyed yet.
        # Put the archive back defensively (the live file must never be missing)
        # and report which step failed rather than mislabelling it.
        if archived is not None and archived.exists():
            try:
                _shutil.copy2(archived, live_path)
            except OSError:
                # 防御性回拷失败：调用方拿到的是「换库被拒」，但归档没能放回去
                # 这件事它看不到，所以要留痕。
                logger.warning(
                    "sqlcipher: could not restore the archive after a refused swap",
                    exc_info=True,
                )
        result["reason"] = f"swap failed: {type(exc).__name__}"
        return result

    # Test-only crash window (design §4.4 row 3): the swap landed but the stale
    # sidecars are still here. Recovery is what the dedicated script measures -- the
    # design's U4 assumed this state cannot be detected, so the script records the
    # actual sidecar shape rather than assuming it.
    maybe_crash("after-swap")

    # 4. Only NOW drop the old database's sidecars.
    #
    #    This must come AFTER the swap, not before. Deleting a `-wal` destroys
    #    whatever was committed into it but not yet checkpointed; doing that before
    #    a swap that can fail would lose committed rows while reporting the adoption
    #    as refused. Windows currently fails the swap first (so the earlier order
    #    happened not to lose data there), but the correctness must not rest on that
    #    ordering accident.
    #
    #    A stale WAL left beside the NEW main file describes pages that no longer
    #    exist, so it still has to go -- just once the swap is known to have landed.
    #    Failures are reported, not raised: the swap already succeeded, so the
    #    caller must know an old sidecar survived rather than be told nothing.
    leftover_sidecars: list[str] = []
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(live_path) + suffix)
        if sidecar.exists():
            try:
                sidecar.unlink()
            except OSError:
                leftover_sidecars.append(sidecar.name)
    if leftover_sidecars:
        result["leftover_sidecars"] = leftover_sidecars
        result["reason"] = "adopted, but stale sidecars could not be removed"

    # 5. P-02 decision (2026-10-19): the plaintext archive must not outlive the
    #    swap. It exists so the swap can be undone; once the converted database is
    #    live and its stale sidecars are gone, keeping it means a whole readable
    #    copy of the database the user just asked to encrypt -- the privacy promise
    #    would be void while the UI says it was kept. Failure to delete is reported
    #    (the archive is still on disk, so the caller can surface it), never raised:
    #    the conversion itself succeeded.
    archive_removed: bool | None = None
    if archived is not None and not keep_rollback_archive:
        try:
            archived.unlink(missing_ok=True)
            archive_removed = True
        except OSError:
            archive_removed = False
            result["rollback_archive_removal_failed"] = True
        result["rollback_archive_removed"] = archive_removed

    result["adopted"] = True
    return result


def sweep_converted_leftovers(directory: Path, pattern: str) -> list[str]:
    """Remove orphaned conversion targets; returns the names removed.

    An adoption that was killed before its swap leaves the converted file behind --
    the process died without reaching any cleanup. Only the next start can sweep it,
    and it must run before an engine opens the database.

    Best-effort by design: a file that cannot be deleted must not stop the start,
    nor stop the others from being removed (same reasoning as
    ``backup.py``'s restore sweep).
    """
    swept: list[str] = []
    for leftover in sorted(directory.glob(pattern)):
        try:
            leftover.unlink()
        except OSError:
            logger.warning(
                "converted leftover not removed: %s", leftover.name, exc_info=True
            )
            continue
        swept.append(leftover.name)
    return swept
