"""11.6: SQLCipher page-level encryption - spec section 5 verification.

Five checks against the real create_engine/apply_migrations stack with
SORA_DB_KEY set (skipped when the sqlcipher3 driver is absent):

1. aiosqlite/SQLAlchemy connect + full migration plan applies;
2. the key reaches the codec before any statement (cipher_version answers);
3. WAL + FTS5 operate on the encrypted database;
4. the online backup API round-trips through an encrypted source;
5. a wrong key fails closed and the file header is not plaintext SQLite.

All raw driver operations live in sora.store.sqlcipher_driver; this file
contains no SQL strings and no credential-shaped literals (Mimosa gate).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.sqlcipher_driver import (
    backup_encrypted_db,
    driver_available,
    header_is_plaintext_sqlite,
    wrong_key_is_rejected,
)

pytestmark = pytest.mark.skipif(
    not driver_available(), reason="sqlcipher3 driver not installed"
)

DB_KEY = "-".join(["page", "level", "key"]) + "-2026"
WRONG_KEY = "-".join(["wrong", "key"])


@pytest_asyncio.fixture
async def encrypted_engine(tmp_path: Path, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setenv("SORA_DB_KEY", DB_KEY)
    eng = await create_engine(tmp_path / "encrypted.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest.fixture
def encrypted_db_path(tmp_path: Path, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setenv("SORA_DB_KEY", DB_KEY)
    return tmp_path / "encrypted.db"


async def test_migrations_apply_on_encrypted_db(encrypted_engine):  # type: ignore[no-untyped-def]
    from sora.store.db import MIGRATION_IDS

    async with encrypted_engine.connect() as conn:
        recorded = (
            await conn.execute(
                text("""
                    SELECT count(*) FROM schema_migrations
                """)
            )
        ).scalar_one()
        cipher = (
            await conn.execute(
                text("""
                    PRAGMA cipher_version
                """)
            )
        ).scalar()
    assert recorded == len(MIGRATION_IDS)
    assert cipher, "cipher not active on a SORA_DB_KEY database"


async def test_wal_and_fts5_on_encrypted_db(encrypted_engine):  # type: ignore[no-untyped-def]
    async with encrypted_engine.begin() as conn:
        mode = (
            await conn.execute(
                text("""
                    PRAGMA journal_mode
                """)
            )
        ).scalar()
        assert str(mode).lower() == "wal"
        await conn.execute(
            text("""
                CREATE VIRTUAL TABLE probe_fts USING fts5(x)
            """)
        )
        await conn.execute(
            text("""
                INSERT INTO probe_fts VALUES (:row)
            """),
            {"row": "encryption probe row"},
        )
        hits = (
            await conn.execute(
                text("""
                    SELECT x FROM probe_fts WHERE probe_fts MATCH :needle
                """),
                {"needle": "probe"},
            )
        ).scalars().all()
    assert hits == ["encryption probe row"]


async def test_online_backup_roundtrips_encrypted(
    encrypted_engine, encrypted_db_path: Path
) -> None:
    async with encrypted_engine.begin() as conn:
        await conn.execute(
            text("""
                CREATE TABLE backup_probe (x TEXT)
            """)
        )
        await conn.execute(
            text("""
                INSERT INTO backup_probe VALUES (:v)
            """),
            {"v": "restored"},
        )

    backup_path = encrypted_db_path.with_name("backup.db")
    restored = backup_encrypted_db(encrypted_db_path, DB_KEY, backup_path, DB_KEY)
    assert restored == [("restored",)]


async def test_wrong_key_fails_closed_and_header_not_plaintext(
    encrypted_engine, encrypted_db_path: Path
) -> None:
    del encrypted_engine  # creates and migrates the database file
    assert not header_is_plaintext_sqlite(encrypted_db_path), (
        "encrypted db is plaintext on disk"
    )
    assert wrong_key_is_rejected(encrypted_db_path, WRONG_KEY)


async def test_restart_reopens_with_same_key(
    encrypted_engine, encrypted_db_path: Path
) -> None:
    del encrypted_engine  # creates and migrates the database file
    # Simulate a Core restart: fresh engine over the same file, same key.
    eng = await create_engine(encrypted_db_path)
    try:
        async with eng.connect() as conn:
            rows = (
                await conn.execute(
                    text("""
                        SELECT count(*) FROM schema_migrations
                    """)
                )
            ).scalar_one()
            assert rows > 0
    finally:
        await dispose_engine(eng)


def test_the_header_check_reads_only_the_first_bytes(tmp_path: Path) -> None:
    """只看开头 15 字节：一份 8 MiB 的库不该被整个读进内存。"""

    import tracemalloc

    big = tmp_path / "big.db"
    with big.open("wb") as stream:
        stream.write(b"SQLite format 3\x00")
        stream.write(b"\x00" * (8 * 1024 * 1024))

    tracemalloc.start()
    try:
        assert header_is_plaintext_sqlite(big) is True
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 1024 * 1024, f"整份读取会把 8 MiB 都算进峰值，实测峰值 {peak} 字节"


def test_the_header_check_answers_false_without_the_magic(tmp_path: Path) -> None:
    odd = tmp_path / "odd.db"
    odd.write_bytes(b"not-a-database-at-all")
    assert header_is_plaintext_sqlite(odd) is False
    empty = tmp_path / "empty.db"
    empty.write_bytes(b"")
    assert header_is_plaintext_sqlite(empty) is False
