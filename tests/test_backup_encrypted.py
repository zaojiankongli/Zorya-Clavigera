"""Backup and restore against a page-encrypted (SQLCipher) database.

§11.6 wires page-level encryption in, and `backup.py` was written before it.
Every other backup test runs on a *plaintext* database, so the encrypted path
was never exercised -- and it was broken: `create_backup` opened the live db
with plain `sqlite3.connect` and no key, so an encrypted file answered
"file is not a database" and the user's backup button simply failed.

Under a privacy vault that is the whole feature, so these two facts are pinned:
the backup must succeed, and the file it writes must stay encrypted.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import text

from sora.config import resolve_paths
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.backup import create_backup, open_backup_read_only, restore_backup
from sora.store.sqlcipher_driver import driver_available, header_is_plaintext_sqlite

pytestmark = pytest.mark.skipif(
    not driver_available(), reason="sqlcipher3 driver not installed"
)

DB_KEY = "backup-encryption-probe-key"


@pytest.fixture
def encrypted_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A migrated, page-encrypted database, and the key that opens it."""
    monkeypatch.setenv("SORA_DB_KEY", DB_KEY)
    p = resolve_paths(data_dir=tmp_path / "data").ensure()
    return p


async def _seed(paths) -> None:
    engine = await create_engine(paths.db_path)
    await apply_migrations(engine)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO app_meta (key, value) VALUES ('probe.marker', 'kept') "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
            )
        )
    await dispose_engine(engine)


async def test_create_backup_works_on_an_encrypted_database(encrypted_paths) -> None:
    """The backup button must not be dead just because the vault is on."""
    paths = encrypted_paths
    await _seed(paths)
    assert not header_is_plaintext_sqlite(paths.db_path)

    res = create_backup(paths)

    bak = paths.backups / f"state-{res['backup_id']}.db"
    assert bak.exists(), "create_backup reported success but wrote no file"
    assert res["database_hash"], "no digest to verify the backup with"


async def test_the_backup_file_stays_encrypted(encrypted_paths) -> None:
    """A backup is still user data: it must not become the plaintext copy.

    This is the security half of the fix. The obvious way to "make backup work"
    is to read through a decrypted connection and write a plain sqlite file --
    which would silently hand anyone with the backups directory a readable copy
    of a database whose whole point was being unreadable without the password.
    """
    paths = encrypted_paths
    await _seed(paths)
    res = create_backup(paths)
    bak = paths.backups / f"state-{res['backup_id']}.db"

    assert not header_is_plaintext_sqlite(bak), (
        "the backup was written in the clear: an encrypted vault's backup must "
        "stay encrypted"
    )
    # And it is not readable without the key.
    with pytest.raises(sqlite3.DatabaseError):
        conn = sqlite3.connect(str(bak))
        try:
            conn.execute("SELECT count(*) FROM app_meta").fetchone()
        finally:
            conn.close()


async def test_an_encrypted_backup_restores_readable_content(encrypted_paths) -> None:
    """Round trip: what was backed up is what comes back, still encrypted."""
    paths = encrypted_paths
    await _seed(paths)
    res = create_backup(paths)

    out = restore_backup(paths, res["backup_id"])
    assert out.get("restored") is True, out

    assert not header_is_plaintext_sqlite(paths.db_path)
    engine = await create_engine(paths.db_path)
    try:
        async with engine.connect() as conn:
            value = await conn.scalar(
                text("SELECT value FROM app_meta WHERE key = 'probe.marker'")
            )
    finally:
        await dispose_engine(engine)
    assert value == "kept"


async def test_inspecting_a_backup_of_an_encrypted_db_works(encrypted_paths) -> None:
    """Clone-for-Inspection reads the backup file, so it needs the key too."""
    paths = encrypted_paths
    await _seed(paths)
    res = create_backup(paths)

    out = open_backup_read_only(paths, res["backup_id"])

    assert out.get("ok") is True, out


async def test_the_upgrade_integrity_check_opens_an_encrypted_db(
    encrypted_paths,
) -> None:
    """The upgrade drill runs on every start, vault users included."""
    from sora.store.upgrade import _integrity_check

    paths = encrypted_paths
    await _seed(paths)

    assert _integrity_check(paths.db_path) == "ok"


async def test_lineage_digest_reads_an_encrypted_db(encrypted_paths) -> None:
    """`open_db_read_only` is used for digests and for backup inspection."""
    from sora.continuity.lineage import digest_db_file

    paths = encrypted_paths
    await _seed(paths)

    assert digest_db_file(paths.db_path)


async def test_lineage_digest_reads_a_plaintext_db_while_a_key_resolves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mirror of the case above, and the second place that asked the wrong source.

    ``open_db_read_only`` reads the runtime page key and, when it found one,
    built a SQLCipher URI -- without ever looking at the file. After onboarding
    that key resolves while the database is still plaintext (creating a vault
    does not re-encrypt an existing file), so ``backup.inspect`` died with
    "file is not a database" for exactly the user who had just secured their
    data, on a file the engine was reading fine.

    ``sora.store.backup._connect`` had the identical defect; this pins the
    second site. The read-only guarantee is asserted too, since that is the
    property the function exists for and switching connection styles could
    quietly drop it.
    """
    from sora.continuity.lineage import digest_db_file, open_db_read_only
    from sora.store.db import _db_key, set_db_key_resolver

    paths = resolve_paths(data_dir=tmp_path / "plain-with-key").ensure()
    monkeypatch.delenv("SORA_DB_KEY", raising=False)
    # 1. The database exists before any key does, so it is plaintext.
    await _seed(paths)
    assert paths.db_path.read_bytes().startswith(b"SQLite format 3")

    # 2. The vault unlocks afterwards; the key now resolves for that file.
    set_db_key_resolver(lambda: DB_KEY)
    try:
        assert _db_key() == DB_KEY, "the key must resolve, or the case is not exercised"

        assert digest_db_file(paths.db_path)

        conn = open_db_read_only(paths.db_path)
        try:
            assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0
            # Read-only must survive the plaintext branch: the whole point of
            # this entry point is that a write attempt fails at the SQLite level.
            with pytest.raises(sqlite3.Error):
                conn.execute("CREATE TABLE must_not_be_created (x)")
        finally:
            conn.close()
    finally:
        set_db_key_resolver(None)


async def _stage(paths, backup_id: str) -> None:
    from sora.store.backup import PENDING_RESTORE_FILE

    (paths.backups / PENDING_RESTORE_FILE).write_text(
        json.dumps(
            {
                "backup_id": backup_id,
                "staged_at": "2026-10-17T00:00:00+00:00",
                "confirm_overwrite": True,
            }
        )
        + "\n",
        encoding="utf-8",
    )


async def test_a_staged_restore_defers_while_the_vault_is_sealed(
    encrypted_paths, monkeypatch
) -> None:
    """A privacy vault starts sealed, and the restore runs before unlock.

    `apply_pending_restore` runs before the engine opens, which is before
    `startup_unlock`. With the vault sealed the page key does not exist yet, so
    the restore cannot read the encrypted live db -- measured as
    `restored: False, error: file is not a database`.

    The marker must survive that: consuming it here would silently discard the
    user's request, and they would restart forever with nothing happening.
    """
    from sora.store.backup import PENDING_RESTORE_FILE, apply_pending_restore

    paths = encrypted_paths
    await _seed(paths)
    res = create_backup(paths)
    await _stage(paths, res["backup_id"])

    # The vault is sealed: no key is available to the process.
    monkeypatch.delenv("SORA_DB_KEY", raising=False)

    out = apply_pending_restore(paths)

    assert out is not None
    assert out["deferred"] is True, out
    assert out["result"]["restored"] is False
    assert (paths.backups / PENDING_RESTORE_FILE).exists(), (
        "the pending-restore marker was consumed while the vault was sealed: "
        "the restore request is silently lost"
    )


async def test_the_deferred_restore_lands_once_the_key_is_available(
    encrypted_paths, monkeypatch
) -> None:
    """The other half of the deferral: it must actually happen later."""
    from sora.store.backup import PENDING_RESTORE_FILE, apply_pending_restore

    paths = encrypted_paths
    await _seed(paths)
    res = create_backup(paths)
    await _stage(paths, res["backup_id"])

    monkeypatch.delenv("SORA_DB_KEY", raising=False)
    first = apply_pending_restore(paths)
    assert first["deferred"] is True

    # Next start, vault unlocked -> the key is back.
    monkeypatch.setenv("SORA_DB_KEY", DB_KEY)
    second = apply_pending_restore(paths)

    assert second is not None
    assert second["result"]["restored"] is True, second
    assert not (paths.backups / PENDING_RESTORE_FILE).exists()


async def test_a_plaintext_db_with_no_key_still_restores(tmp_path, monkeypatch) -> None:
    """Negative control: a deferral must key on the file, not on the vault.

    A plaintext database with no key available is perfectly readable, so a
    failed restore there is a real failure and must consume the marker rather
    than retry forever. Without this control, "sealed" could degenerate into
    "no key", which would make every keyless failure permanent.
    """
    from sora.store.backup import PENDING_RESTORE_FILE, apply_pending_restore

    monkeypatch.delenv("SORA_DB_KEY", raising=False)
    paths = resolve_paths(data_dir=tmp_path / "plain").ensure()
    await _seed(paths)
    assert paths.db_path.read_bytes().startswith(b"SQLite format 3"), (
        "control case must be a plaintext database"
    )
    res = create_backup(paths)
    await _stage(paths, res["backup_id"])

    out = apply_pending_restore(paths)

    assert out is not None
    assert out.get("deferred") is not True, out
    assert out["result"]["restored"] is True, out
    assert not (paths.backups / PENDING_RESTORE_FILE).exists()


async def test_backup_works_when_a_key_resolves_but_the_file_is_plaintext(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mirror image of the defect above: key present, file still plaintext.

    Creating a vault does not re-encrypt an existing database -- ``create_engine``
    promises "existing installs are untouched", and nothing in the tree calls a
    re-encrypt step. But the vault's resolver starts handing out a page key as
    soon as it unlocks, so after onboarding there is a real window where the key
    resolves and the live file is still plaintext. ``_connect`` asked the
    resolver and got a key, handed it to a plaintext file, and SQLCipher answered
    "file is not a database" -- so the backup button died for every user who had
    just created a vault, while the engine went on reading that same file.

    Both facts are pinned: the backup must succeed, and it must come out
    plaintext like its source (a backup encrypted differently from its source
    cannot be restored).
    """
    from sora.store.db import _db_key, set_db_key_resolver

    paths = resolve_paths(data_dir=tmp_path / "vaulted").ensure()
    monkeypatch.delenv("SORA_DB_KEY", raising=False)
    # 1. The engine boots with no vault: the database is created plaintext.
    #    This is the real order -- the file exists before any key does.
    await _seed(paths)
    assert paths.db_path.read_bytes().startswith(b"SQLite format 3"), (
        "setup must leave a plaintext database for this case to mean anything"
    )

    # 2. The vault is unlocked afterwards, so a key now resolves for a file that
    #    was never re-encrypted.
    set_db_key_resolver(lambda: DB_KEY)
    try:
        assert _db_key() == DB_KEY, "the key must resolve, or the case is not exercised"

        res = create_backup(paths)

        bak = paths.backups / f"state-{res['backup_id']}.db"
        assert bak.exists(), "create_backup reported success but wrote no file"
        assert header_is_plaintext_sqlite(bak), (
            "the backup must match its plaintext source, not be encrypted"
        )
    finally:
        set_db_key_resolver(None)
