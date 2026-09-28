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

from pathlib import Path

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
    """True when the file starts with the well-known plaintext SQLite magic."""
    return db_path.read_bytes()[:15] == b"SQLite format 3"


def wrong_key_is_rejected(db_path: Path, wrong_key: str) -> bool:
    """Open with a wrong key; any read of the schema must raise (fail-closed)."""
    import sqlcipher3

    conn = sqlcipher3.connect(**build_connect_kwargs(db_path, wrong_key))
    try:
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except Exception:  # noqa: BLE001 - any cipher error is the required behavior
        return True
    finally:
        conn.close()
    return False
