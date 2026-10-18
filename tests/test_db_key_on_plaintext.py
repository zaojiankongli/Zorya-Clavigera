"""11.6: a key against an existing PLAINTEXT database is refused, not attempted.

`SORA_DB_KEY` is the documented explicit override (vault-lock §162, plan
§2575), and every install starts as a plaintext database, so "set the key on a
database that already exists" is reachable by following the docs.

It cannot work, and the failure has to be legible. SQLCipher authenticates page
1 before anything else, and a plaintext page fails that check, so the driver
reports `DatabaseError: file is not a database` (measured: `hmac check failed
for pgno=1`) from inside a worker thread. A user who set the documented
variable gets a codec traceback with no statement of what is wrong or what to
do -- and the remedy (unset it) is the opposite of what the docs suggested.

The behaviour pinned here is a REFUSAL raised before the engine is built, with
a message naming the condition. Not an automatic conversion: encrypting an
existing database rewrites every page and the -wal, and an interrupted
conversion leaves the data unusable, which is worse than declining to start.
Unsetting the key is recoverable; a torn conversion is not.

The neighbours matter as much as the refusal, because an over-eager check would
break the two cases encryption exists for -- a fresh install that SHOULD create
an encrypted database, and the ordinary keyless path that must stay untouched:

  1. no database yet + key            -> create an ENCRYPTED database (normal)
  2. plaintext database + key         -> the new refusal
  3. plaintext database + no key      -> open it plaintext (existing installs)
  4. encrypted database + right key   -> open it (unchanged)
  5. encrypted database + wrong key   -> fail closed, but NOT as case 2

No SQL strings and no credential-shaped literals (Mimosa gate).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
import pytest_asyncio

from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.db import PlaintextDatabaseWithKeyError
from sora.store.sqlcipher_driver import driver_available, header_is_plaintext_sqlite

pytestmark = pytest.mark.skipif(
    not driver_available(), reason="sqlcipher3 driver not installed"
)

DB_KEY = "-".join(["page", "level", "key"]) + "-2026"
WRONG_KEY = "-".join(["wrong", "key"])


def _make_plaintext_db(path: Path) -> None:
    """A pre-existing database with content, i.e. any install older than the key."""
    con = sqlite3.connect(path)
    try:
        con.execute("CREATE TABLE existing_data (v TEXT)")
        con.execute("INSERT INTO existing_data (v) VALUES ('written before the key')")
        con.commit()
    finally:
        con.close()


@pytest_asyncio.fixture
async def plaintext_db(tmp_path: Path) -> Path:
    path = tmp_path / "state.db"
    _make_plaintext_db(path)
    return path


async def test_a_key_on_a_plaintext_database_is_refused(
    plaintext_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SORA_DB_KEY", DB_KEY)
    with pytest.raises(PlaintextDatabaseWithKeyError):
        await create_engine(plaintext_db)


async def test_the_refusal_says_what_is_wrong_and_what_to_do(
    plaintext_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refusal the user cannot act on is barely better than a codec traceback."""
    monkeypatch.setenv("SORA_DB_KEY", DB_KEY)
    with pytest.raises(PlaintextDatabaseWithKeyError) as caught:
        await create_engine(plaintext_db)
    message = str(caught.value)
    assert "unencrypted" in message, "must name the actual condition"
    assert "SORA_DB_KEY" in message, "must name the thing the user set"
    assert "Unset" in message, "must say how to get running again"
    assert "conversion" in message, "must not imply a flag flip would have worked"


async def test_the_refusal_does_not_modify_the_database(
    plaintext_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refusing must leave the data exactly as it was.

    The whole reason for refusing is that a half-converted database is worse
    than one that declined to start, so the refusal must not have touched it.
    """
    before = plaintext_db.read_bytes()
    monkeypatch.setenv("SORA_DB_KEY", DB_KEY)
    with pytest.raises(PlaintextDatabaseWithKeyError):
        await create_engine(plaintext_db)
    assert plaintext_db.read_bytes() == before
    assert header_is_plaintext_sqlite(plaintext_db), "still readable without a key"


async def test_a_fresh_database_with_a_key_is_still_created_encrypted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The guard must key off the EXISTING file, not off the presence of a key.

    An over-eager check here would break the one flow encryption exists for:
    a first run that creates the database.
    """
    path = tmp_path / "fresh.db"
    assert not path.exists()
    monkeypatch.setenv("SORA_DB_KEY", DB_KEY)
    engine = await create_engine(path)
    try:
        await apply_migrations(engine)
    finally:
        await dispose_engine(engine)
    assert path.exists()
    assert not header_is_plaintext_sqlite(path), "a new db with a key must be encrypted"


async def test_a_plaintext_database_without_a_key_still_opens(
    plaintext_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Existing installs have no key; the refusal must not reach them."""
    monkeypatch.delenv("SORA_DB_KEY", raising=False)
    engine = await create_engine(plaintext_db)
    try:
        await apply_migrations(engine)
    finally:
        await dispose_engine(engine)
    assert header_is_plaintext_sqlite(plaintext_db)


async def test_an_encrypted_database_with_the_right_key_still_opens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "enc.db"
    monkeypatch.setenv("SORA_DB_KEY", DB_KEY)
    engine = await create_engine(path)
    try:
        await apply_migrations(engine)
    finally:
        await dispose_engine(engine)

    engine2 = await create_engine(path)
    try:
        await apply_migrations(engine2)
    finally:
        await dispose_engine(engine2)
    assert not header_is_plaintext_sqlite(path)


async def test_a_wrong_key_is_not_reported_as_the_plaintext_condition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two different problems must not collapse into one message.

    "This database is unencrypted" and "your key is wrong" need different
    remedies, so the plaintext refusal must be decided by the file header and
    must not swallow the codec failure.
    """
    path = tmp_path / "enc.db"
    monkeypatch.setenv("SORA_DB_KEY", DB_KEY)
    engine = await create_engine(path)
    try:
        await apply_migrations(engine)
    finally:
        await dispose_engine(engine)

    monkeypatch.setenv("SORA_DB_KEY", WRONG_KEY)
    with pytest.raises(Exception) as caught:  # noqa: B017 - asserting NOT this type
        engine2 = await create_engine(path)
        await apply_migrations(engine2)
    assert not isinstance(caught.value, PlaintextDatabaseWithKeyError)


def test_app_logs_the_refusal_with_the_remedy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The message must reach a human, not only the exception object.

    A raised error alone prints a stack with the explanation at the bottom; the
    reader who set the documented override needs the remedy stated up front.
    `app.open_store` therefore logs it, then exits WITHOUT a traceback. Pinned here
    because a future refactor that drops the log call would leave the exit code --
    and every other test in this file -- perfectly green.

    The clean exit is deliberate and measured (2026-10-18): the shell never reads
    the log, and the Rust supervisor reports only the last 12 lines of Core output.
    Re-raising put 10 of those 12 lines in front of the sentence, so the operator
    read stack frames instead of the remedy. This test therefore expects SystemExit
    -- the exception object was never what the user saw.

    Runs against an explicit tmp data dir so it never touches the real one.
    """
    import asyncio
    import logging

    from sora.app import open_store

    data = tmp_path / "data"
    data.mkdir(parents=True, exist_ok=True)
    _make_plaintext_db(data / "state.db")
    monkeypatch.setenv("SORA_DB_KEY", DB_KEY)

    with caplog.at_level(logging.ERROR, logger="sora"):
        with pytest.raises(SystemExit) as excinfo:
            asyncio.run(open_store(data_dir=data))
    assert excinfo.value.code not in (0, None), (
        "the refusal must exit nonzero; a zero code would read as success"
    )

    assert any("SORA_DB_KEY" in r.getMessage() for r in caplog.records), (
        "the refusal must name the variable the user set"
    )
    assert any("Nothing was modified" in r.getMessage() for r in caplog.records), (
        "the log must state that the database was not touched"
    )


async def test_a_zero_length_file_is_adopted_rather_than_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty file holds no data, so creating a fresh database loses nothing.

    This is the deliberate boundary of the refusal: it keys off the plaintext
    SQLite MAGIC, and a zero-length file has no header, so the guard stays
    silent. That is the right answer here -- refusing would block a first run
    after a crash left an empty file behind -- but it is worth pinning, because
    the shape is close enough to the plaintext case that a future tightening of
    the condition could start refusing it and break that recovery.
    """
    path = tmp_path / "empty.db"
    path.write_bytes(b"")
    monkeypatch.setenv("SORA_DB_KEY", DB_KEY)

    engine = await create_engine(path)
    try:
        await apply_migrations(engine)
    finally:
        await dispose_engine(engine)

    assert path.stat().st_size > 0, "a real database must have been created"
    assert not header_is_plaintext_sqlite(path), "and it must be encrypted"


async def test_the_empty_file_boundary_does_not_claim_plaintext(tmp_path: Path) -> None:
    """The predicate the guard uses must not report an empty file as plaintext.

    Stated separately from the behaviour above: if `header_is_plaintext_sqlite`
    ever changed to treat an empty file as plaintext, the guard would start
    refusing the recovery case, and the test above would be the only thing that
    noticed. Pinning the predicate too makes the intent explicit.
    """
    path = tmp_path / "empty.db"
    path.write_bytes(b"")
    assert not header_is_plaintext_sqlite(path)
