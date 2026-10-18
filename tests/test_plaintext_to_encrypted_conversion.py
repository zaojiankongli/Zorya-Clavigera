"""The plaintext -> encrypted conversion primitive.

Every install today keeps `state.db` plaintext: the engine is created before the
vault exists, and nothing re-encrypts an existing file afterwards. Rounds 47-50
made that visible in the UI; this adds the missing capability itself, as a
primitive the caller can verify before adopting.

Deliberately NOT wired into boot. Round 23 measured that reordering startup so a
key exists earlier makes an existing plaintext database fail with
"file is not a database" -- i.e. a naive fix bricks installs. So the conversion is
a copy: build it, prove the rows survive, and only then let a caller promote it.

These tests skip when sqlcipher3 is absent (it is an optional extra), and they say
so rather than passing vacuously.
"""

from __future__ import annotations

import pathlib
import sqlite3

import pytest

from sora.store.sqlcipher_driver import (
    convert_plaintext_to_encrypted,
    driver_available,
    header_is_plaintext_sqlite,
    plaintext_conversion_is_readable,
    wrong_key_is_rejected,
)

pytestmark = pytest.mark.skipif(
    not driver_available(),
    reason="sqlcipher3 is an optional extra; the conversion cannot be exercised without it",
)

KEY = "conversion-test-key-0123456789"
ROWS = [("t1", "remember-the-cat"), ("t2", "第二个想法"), ("t3", "third")]


@pytest.fixture
def plaintext_db(tmp_path: pathlib.Path) -> pathlib.Path:
    path = tmp_path / "state.db"
    con = sqlite3.connect(str(path))
    con.execute("CREATE TABLE thoughts (id TEXT PRIMARY KEY, body TEXT NOT NULL)")
    con.executemany("INSERT INTO thoughts (id, body) VALUES (?, ?)", ROWS)
    con.commit()
    con.close()
    assert header_is_plaintext_sqlite(path), "precondition: the source is plaintext"
    return path


def test_conversion_preserves_every_row_including_non_ascii(
    plaintext_db: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    """The rows must survive, not just the header.

    A conversion that only changes the file header would pass a naive check while
    silently losing the data. Assert the content through the key.
    """
    dest = tmp_path / "enc.db"
    convert_plaintext_to_encrypted(plaintext_db, dest, KEY)

    assert dest.exists()
    assert not header_is_plaintext_sqlite(dest), (
        "the converted file must not begin with the plaintext SQLite header"
    )

    import sqlcipher3

    con = sqlcipher3.connect(str(dest))
    try:
        con.execute(f"PRAGMA key = '{KEY}'")
        got = con.execute("SELECT id, body FROM thoughts ORDER BY id").fetchall()
    finally:
        con.close()
    assert got == ROWS, f"conversion must preserve content exactly, got {got}"


def test_the_converted_file_is_key_gated(
    plaintext_db: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    """Two separate claims: a wrong key is refused, and plaintext reads fail.

    These are different failure modes. A file could refuse a wrong key yet still
    be readable by any plain SQLite client (if the export wrote plaintext pages),
    which would make the conversion cosmetic.
    """
    dest = tmp_path / "enc.db"
    convert_plaintext_to_encrypted(plaintext_db, dest, KEY)

    assert wrong_key_is_rejected(dest, "wrong-key"), (
        "a wrong key must be refused; otherwise the file is not really encrypted"
    )

    plain = sqlite3.connect(str(dest))
    try:
        with pytest.raises(sqlite3.DatabaseError):
            plain.execute("SELECT count(*) FROM thoughts").fetchone()
    finally:
        plain.close()


def test_the_source_is_left_untouched(
    plaintext_db: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    """The primitive is a COPY: a failed or abandoned conversion must not cost data.

    This is what makes it safe to attempt on a live install. If the source were
    modified in place, an interruption mid-conversion would destroy the database
    with no rollback.
    """
    before = plaintext_db.read_bytes()
    dest = tmp_path / "enc.db"
    convert_plaintext_to_encrypted(plaintext_db, dest, KEY)
    after = plaintext_db.read_bytes()
    assert before == after, "the source database must be byte-identical afterwards"
    assert header_is_plaintext_sqlite(plaintext_db)


def test_it_refuses_to_overwrite_an_existing_target(
    plaintext_db: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    """Exporting into a populated file would append two databases together.

    A conversion that silently mixes a stale target with the live one produces a
    file nobody can reason about, so this must fail before writing.
    """
    dest = tmp_path / "enc.db"
    dest.write_bytes(b"already here")
    with pytest.raises(FileExistsError):
        convert_plaintext_to_encrypted(plaintext_db, dest, KEY)


def test_it_refuses_a_source_that_is_already_encrypted(
    plaintext_db: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    """Exporting an encrypted file needs ITS key, which this function does not take.

    Without this guard the export would read ciphertext pages as if plaintext and
    write a garbage target that looks converted.
    """
    enc = tmp_path / "enc.db"
    convert_plaintext_to_encrypted(plaintext_db, enc, KEY)
    second = tmp_path / "enc2.db"
    with pytest.raises(ValueError):
        convert_plaintext_to_encrypted(enc, second, KEY)


def test_the_readability_probe_distinguishes_good_from_bad(
    plaintext_db: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    """Negative control: the proof helper must be able to say NO.

    If `plaintext_conversion_is_readable` returned True unconditionally it would
    rubber-stamp a broken conversion, so require False for a wrong key and for a
    file that was never converted.
    """
    dest = tmp_path / "enc.db"
    convert_plaintext_to_encrypted(plaintext_db, dest, KEY)

    assert plaintext_conversion_is_readable(dest, KEY, "thoughts") is True
    assert plaintext_conversion_is_readable(dest, "wrong-key", "thoughts") is False
    # A plaintext file is not a valid "converted" target either.
    assert plaintext_conversion_is_readable(plaintext_db, KEY, "thoughts") is False


def test_conversion_reads_through_an_uncheckpointed_wal(tmp_path: pathlib.Path) -> None:
    """The source may still be in WAL mode with recent commits uncheckpointed.

    Measured 2026-10-18: copying the main file ALONE from a live WAL database
    yielded ``no such table: thoughts`` -- the entire schema was still in the
    -wal. That makes "did the caller checkpoint first?" a hidden precondition, so
    this test holds a live connection open (no close, so no checkpoint) and
    requires the conversion to see every committed row anyway.

    If a future refactor opens the source via a copy of the main file instead of
    a connection to it, this test is what catches the data loss.
    """
    src = tmp_path / "wal-src.db"
    con = sqlite3.connect(str(src))
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE thoughts (id TEXT PRIMARY KEY, body TEXT NOT NULL)")
    con.executemany(
        "INSERT INTO thoughts (id, body) VALUES (?, ?)",
        [(f"w{i}", f"wal-{i}") for i in range(120)],
    )
    con.commit()
    # Deliberately NOT closed: the WAL still holds the schema and the rows.
    assert pathlib.Path(str(src) + "-wal").exists(), "precondition: WAL is live"

    dest = tmp_path / "enc.db"
    convert_plaintext_to_encrypted(src, dest, KEY)

    import sqlcipher3

    enc = sqlcipher3.connect(str(dest))
    try:
        enc.execute(f"PRAGMA key = '{KEY}'")
        got = enc.execute("SELECT count(*) FROM thoughts").fetchone()[0]
    finally:
        enc.close()
    con.close()

    assert got == 120, (
        "rows committed to the WAL must all survive the conversion; a main-file "
        f"copy would have found no schema at all. got {got}"
    )


def test_the_converted_file_needs_no_sidecars(tmp_path: pathlib.Path) -> None:
    """An adopter promoting only the main file must not lose rows.

    `backup.py` clears the live db's -wal/-shm before its atomic replace for this
    reason. Measured 2026-10-18: the conversion creates no sidecars and the main
    file alone is complete, so a swap of just that file is sound. Pinning it keeps
    a future change (e.g. exporting with journal_mode=WAL) from silently making
    the target depend on sidecars a swap would drop.
    """
    src = tmp_path / "src.db"
    con = sqlite3.connect(str(src))
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE thoughts (id TEXT PRIMARY KEY, body TEXT NOT NULL)")
    con.executemany(
        "INSERT INTO thoughts (id, body) VALUES (?, ?)",
        [(f"s{i}", f"row-{i}") for i in range(200)],
    )
    con.commit()
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.commit()
    con.close()

    dest = tmp_path / "enc.db"
    convert_plaintext_to_encrypted(src, dest, KEY)

    # Remove any sidecars, as an atomic swap of the main file would.
    for suffix in ("-wal", "-shm"):
        sidecar = pathlib.Path(str(dest) + suffix)
        if sidecar.exists():
            sidecar.unlink()

    import sqlcipher3

    enc = sqlcipher3.connect(str(dest))
    try:
        enc.execute(f"PRAGMA key = '{KEY}'")
        got = enc.execute("SELECT count(*) FROM thoughts").fetchone()[0]
    finally:
        enc.close()
    assert got == 200, (
        "the main converted file must be complete on its own; if this drops rows "
        f"the adopter must copy sidecars too. got {got}"
    )


def test_a_truncated_target_is_rejected_by_the_readability_proof(
    plaintext_db: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    """Interruption detection: a half-written target must not read as good.

    If the process dies mid-export, the leftover target is what an adopter would
    find. It must fail the proof so the broken file can be refused instead of
    swapped in over a working database.
    """
    dest = tmp_path / "enc.db"
    convert_plaintext_to_encrypted(plaintext_db, dest, KEY)

    partial = tmp_path / "enc-partial.db"
    partial.write_bytes(dest.read_bytes()[:4096])
    assert plaintext_conversion_is_readable(partial, KEY, "thoughts") is False, (
        "a truncated target must not pass the readability proof; otherwise a "
        "crashed conversion could be promoted as if it succeeded"
    )
