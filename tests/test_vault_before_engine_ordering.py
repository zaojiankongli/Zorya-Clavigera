"""The vault/engine ordering fix: what is exposed, and when.

Measured 2026-10-18 with real boots (`core/dist/_bootmatrix.py`, five cases, all
passing): the vault used to be constructed AFTER the engine, so

  * an encrypted database could not be opened at all -- not even with a convenience
    vault that unlocks itself via DPAPI, so a machine holding the key was locked out
    of its own data; and
  * a staged conversion could never land, because its marker re-deferred on every
    start.

The fix brings the vault up before the engine and exposes its key only while the
live database is actually encrypted (or while a conversion that needs it is staged).
The exposure rule is the part that keeps plaintext installs working: exposing a key
for a plaintext database trips PlaintextDatabaseWithKeyError and refuses to start --
the bricking measured in an earlier round.

These tests cover the pieces that can be checked without booting Core. The five-case
boot matrix is a separate on-demand script because it starts Core seven times.
"""

from __future__ import annotations

import pathlib

import pytest

from sora.app import _live_database_is_encrypted, open_store
from sora.store.sqlcipher_driver import driver_available, header_is_plaintext_sqlite

pytestmark = pytest.mark.asyncio


@pytest.mark.skipif(not driver_available(), reason="sqlcipher3 not installed")
async def test_a_missing_or_empty_database_is_not_encrypted(tmp_path: pathlib.Path) -> None:
    """Nothing to decrypt means "not encrypted", so no key is exposed for it.

    Getting this wrong in the eager direction would expose a key for a fresh install
    and refuse to start it -- the worst possible outcome.
    """
    missing = tmp_path / "state.db"
    assert _live_database_is_encrypted(missing) is False

    empty = tmp_path / "empty.db"
    empty.write_bytes(b"")
    assert _live_database_is_encrypted(empty) is False, (
        "a zero-length file holds nothing; treating it as encrypted would block a "
        "first start after a crash left an empty file behind"
    )


@pytest.mark.skipif(not driver_available(), reason="sqlcipher3 not installed")
async def test_a_plaintext_database_is_not_encrypted(tmp_path: pathlib.Path) -> None:
    """The common case: an existing plaintext install must not be seen as encrypted."""
    import sqlite3

    db = tmp_path / "state.db"
    con = sqlite3.connect(str(db))
    con.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")
    con.commit()
    con.close()
    assert header_is_plaintext_sqlite(db)
    assert _live_database_is_encrypted(db) is False


@pytest.mark.skipif(not driver_available(), reason="sqlcipher3 not installed")
async def test_an_encrypted_database_is_recognised(tmp_path: pathlib.Path) -> None:
    """Positive control: without this the helper could always answer False and pass
    every test above while the fix does nothing."""
    import sqlite3

    from sora.store.sqlcipher_driver import convert_plaintext_to_encrypted

    plain = tmp_path / "seed.db"
    con = sqlite3.connect(str(plain))
    con.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")
    con.commit()
    con.close()
    enc = tmp_path / "state.db"
    convert_plaintext_to_encrypted(plain, enc, "matrix-key-0123456789")
    assert _live_database_is_encrypted(enc) is True


async def test_open_store_does_not_create_a_vault_when_none_exists(
    tmp_path: pathlib.Path,
) -> None:
    """The vault is only constructed when its file is already there.

    Constructing one implicitly would make every zero-vault install suddenly have a
    vault -- and, with DPAPI, silently switch on the key that the exposure rules then
    have to reason about.
    """
    from sora.store import dispose_engine

    data = tmp_path / "data"
    data.mkdir(parents=True, exist_ok=True)
    paths, engine, _applied = await open_store(data_dir=data)
    try:
        assert not paths.vault_path.exists(), "open_store must not create a vault file"
    finally:
        await dispose_engine(engine)
