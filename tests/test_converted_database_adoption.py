"""Adopting a converted database: verify, roll back, and clean up.

Round 53 ended with a sharp edge recorded in the docs: DETECTABLE != CLEANED UP.
A truncated conversion target failed the readability proof, but nothing acted on
that verdict and nothing removed the leftover -- so a bad file could sit there
waiting to be promoted, or trip the "target already exists" guard on the next run.

`adopt_converted_database` closes that: it proves the candidate through its key
BEFORE touching anything, archives the live database first, drops stale WAL/SHM so
two databases are never paired, swaps atomically, and restores the archive if the
swap fails. The converted file is the staging area, so it is either promoted
(gone) or removed -- there is no separate temp to leak.

These tests skip when sqlcipher3 is absent (optional extra) rather than passing
vacuously.
"""

from __future__ import annotations

import pathlib
import sqlite3

import pytest

from sora.store.sqlcipher_driver import (
    adopt_converted_database,
    convert_plaintext_to_encrypted,
    driver_available,
    header_is_plaintext_sqlite,
    plaintext_conversion_is_readable,
    sweep_converted_leftovers,
)

pytestmark = pytest.mark.skipif(
    not driver_available(),
    reason="sqlcipher3 is an optional extra; adoption cannot be exercised without it",
)

KEY = "adoption-test-key-0123456789"
ROWS = [(f"t{i}", f"body-{i}") for i in range(40)]


def make_plain(path: pathlib.Path, rows: list[tuple[str, str]] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    con.execute("CREATE TABLE thoughts (id TEXT PRIMARY KEY, body TEXT NOT NULL)")
    con.executemany("INSERT INTO thoughts (id, body) VALUES (?, ?)", rows or ROWS)
    con.commit()
    con.close()


def encrypted_rows(path: pathlib.Path, key: str = KEY) -> object:
    import sqlcipher3

    con = sqlcipher3.connect(str(path))
    try:
        con.execute(f"PRAGMA key = '{key}'")
        return con.execute("SELECT count(*) FROM thoughts").fetchone()[0]
    except Exception as exc:  # noqa: BLE001
        return f"<{type(exc).__name__}>"
    finally:
        con.close()


@pytest.fixture
def live_db(tmp_path: pathlib.Path) -> pathlib.Path:
    path = tmp_path / "data" / "state.db"
    make_plain(path)
    assert header_is_plaintext_sqlite(path), "precondition: the live db is plaintext"
    return path


def test_a_verified_candidate_is_adopted_and_the_rows_survive(
    live_db: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    """The whole point: the live file becomes encrypted and the data is still there.

    Asserting only "adopted: True" would pass even if the swap corrupted the
    database, so read the rows back through the key.
    """
    candidate = tmp_path / "data" / "state.db.enc-candidate"
    convert_plaintext_to_encrypted(live_db, candidate, KEY)

    result = adopt_converted_database(
        live_db, candidate, KEY, "thoughts",
        caller_has_no_engine=True,
    )

    assert result["adopted"] is True, result
    assert header_is_plaintext_sqlite(live_db) is False, "live must now be encrypted"
    assert encrypted_rows(live_db) == len(ROWS)
    assert not candidate.exists(), (
        "the converted file is the staging area: once promoted it must be gone, "
        "otherwise a second adoption would find a stray target"
    )


def test_a_rollback_copy_of_the_plaintext_original_is_kept(
    live_db: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    """Adoption is destructive, so there must be a way back.

    The archived copy must be the ORIGINAL plaintext database, byte for byte --
    not a re-export, which could silently differ.
    """
    original = live_db.read_bytes()
    candidate = tmp_path / "data" / "state.db.enc-candidate"
    convert_plaintext_to_encrypted(live_db, candidate, KEY)
    rollback = tmp_path / "rollback"

    result = adopt_converted_database(
        live_db, candidate, KEY, "thoughts", rollback_dir=rollback,
        caller_has_no_engine=True, keep_rollback_archive=True,
    )
    assert result["adopted"] is True

    archived = rollback / live_db.name
    assert archived.exists(), "a rollback copy must exist after a destructive swap"
    assert archived.read_bytes() == original, (
        "the archive must be the original bytes, so a wrong adoption is recoverable"
    )
    assert header_is_plaintext_sqlite(archived)


def test_the_archive_contains_rows_that_were_still_in_the_wal(
    live_db: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    """A rollback that silently loses rows is worse than none -- it is trusted.

    Measured 2026-10-18: with 100 committed but uncheckpointed rows in the -wal, a
    plain copy of the main file archived only 200 of 300 rows. The archive is the
    user's way back from a wrong adoption, so missing rows there means the recovery
    silently destroys data that existed before the conversion.

    The archive step therefore checkpoints first; this test holds rows in the WAL
    and requires every one of them to be present in the archived copy.
    """
    import sqlite3

    # Commit extra rows WITHOUT checkpointing them into the main file.
    con = sqlite3.connect(str(live_db))
    con.execute("PRAGMA journal_mode=WAL")
    con.executemany(
        "INSERT INTO thoughts (id, body) VALUES (?, ?)",
        [(f"wal-{i}", f"w{i}") for i in range(50)],
    )
    con.commit()
    wal = pathlib.Path(str(live_db) + "-wal")
    assert wal.exists() and wal.stat().st_size > 0, "precondition: rows are in the WAL"
    live_total = con.execute("SELECT count(*) FROM thoughts").fetchone()[0]
    con.close()  # NOTE: closing checkpoints -- so reopen and use a second handle.

    # Re-seed and use a live handle that is NOT closed during the archive step.
    con2 = sqlite3.connect(str(live_db))
    con2.execute("PRAGMA journal_mode=WAL")
    con2.executemany(
        "INSERT INTO thoughts (id, body) VALUES (?, ?)",
        [(f"wal2-{i}", f"w{i}") for i in range(30)],
    )
    con2.commit()
    live_total = con2.execute("SELECT count(*) FROM thoughts").fetchone()[0]

    candidate = tmp_path / "data" / "state.db.enc-candidate"
    convert_plaintext_to_encrypted(live_db, candidate, KEY)
    rollback = tmp_path / "rollback"

    result = adopt_converted_database(
        live_db, candidate, KEY, "thoughts", rollback_dir=rollback,
        caller_has_no_engine=True, keep_rollback_archive=True,
    )
    con2.close()

    archived = rollback / live_db.name
    assert archived.exists(), f"an archive must be written: {result}"
    probe = sqlite3.connect(str(archived))
    try:
        archived_rows = probe.execute("SELECT count(*) FROM thoughts").fetchone()[0]
    finally:
        probe.close()
    assert archived_rows == live_total, (
        "the rollback archive must contain the committed WAL rows too; "
        f"archived {archived_rows} of {live_total} -- restoring it would lose "
        "data that existed before the conversion"
    )


def test_restoring_the_archive_really_brings_the_rows_back(
    live_db: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    """The safety claim, exercised rather than assumed.

    Earlier tests only checked that an archive file exists. This one performs the
    recovery a user (or support engineer) would: put the archive back over the live
    file, then read the rows as plaintext. If the archive is subtly incomplete or
    not a valid database, this is where it shows.
    """
    import shutil
    import sqlite3

    candidate = tmp_path / "data" / "state.db.enc-candidate"
    convert_plaintext_to_encrypted(live_db, candidate, KEY)
    rollback = tmp_path / "rollback"

    result = adopt_converted_database(
        live_db, candidate, KEY, "thoughts", rollback_dir=rollback,
        caller_has_no_engine=True, keep_rollback_archive=True,
    )
    assert result["adopted"] is True
    assert not header_is_plaintext_sqlite(live_db), "precondition: conversion landed"

    archived = rollback / live_db.name
    shutil.copy2(archived, live_db)  # the recovery operation

    assert header_is_plaintext_sqlite(live_db), "the restored file must be plaintext"
    con = sqlite3.connect(str(live_db))
    try:
        got = con.execute("SELECT count(*) FROM thoughts").fetchone()[0]
    finally:
        con.close()
    assert got == len(ROWS), (
        f"restoring the rollback must bring every original row back, got {got}"
    )


def test_an_unreadable_candidate_is_refused_and_removed(
    live_db: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    """DETECTABLE becomes CLEANED UP: the bad file must not be left behind.

    A truncated export is what a killed conversion leaves. Refusing it is half the
    job; leaving it on disk means the next attempt hits the "target exists" guard,
    and a later careless caller could promote it. It must be deleted.
    """
    good = tmp_path / "data" / "good.enc"
    convert_plaintext_to_encrypted(live_db, good, KEY)
    truncated = tmp_path / "data" / "state.db.enc-candidate"
    truncated.write_bytes(good.read_bytes()[:4096])
    assert plaintext_conversion_is_readable(truncated, KEY, "thoughts") is False

    before = live_db.read_bytes()
    result = adopt_converted_database(
        live_db, truncated, KEY, "thoughts",
        caller_has_no_engine=True,
    )

    assert result["adopted"] is False, result
    assert "unreadable" in str(result["reason"])
    assert not truncated.exists(), "an unreadable candidate must be removed, not kept"
    assert live_db.read_bytes() == before, "the live database must be untouched"
    # And still usable as plaintext.
    con = sqlite3.connect(str(live_db))
    try:
        assert con.execute("SELECT count(*) FROM thoughts").fetchone()[0] == len(ROWS)
    finally:
        con.close()


def test_adoption_refuses_when_the_live_database_is_already_encrypted(
    tmp_path: pathlib.Path,
) -> None:
    """Replacing an encrypted live db needs ITS key, which adoption does not take.

    Overwriting it would destroy a vault-protected database with no way back, so
    this must refuse. The candidate must survive so it is not lost by the refusal.
    """
    seed = tmp_path / "seed.db"
    make_plain(seed)
    live = tmp_path / "state.db"
    convert_plaintext_to_encrypted(seed, live, KEY)  # live is encrypted now
    assert not header_is_plaintext_sqlite(live)

    other = tmp_path / "other.db"
    make_plain(other, rows=[("only", "row")])
    candidate = tmp_path / "state.db.enc-candidate"
    convert_plaintext_to_encrypted(other, candidate, KEY)

    before_live = live.read_bytes()
    result = adopt_converted_database(live, candidate, KEY, "thoughts", caller_has_no_engine=True)

    assert result["adopted"] is False, result
    assert "not plaintext" in str(result["reason"]), (
        f"the refusal must name the real reason, got {result['reason']!r}"
    )
    assert live.read_bytes() == before_live, "an encrypted live db must not be touched"
    assert candidate.exists(), "refusing must not destroy the candidate"


def test_a_missing_candidate_is_reported_without_touching_the_live_file(
    live_db: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    """The ordinary "nothing to do" path must not archive or modify anything."""
    before = live_db.read_bytes()
    result = adopt_converted_database(
        live_db, tmp_path / "nope.enc", KEY, "thoughts",
        caller_has_no_engine=True,
    )
    assert result["adopted"] is False
    assert "missing" in str(result["reason"])
    assert live_db.read_bytes() == before


def test_stale_wal_and_shm_are_dropped_before_the_swap(
    live_db: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    """An old WAL must not survive to be paired with the new main file.

    `backup.py` does the same before its atomic replace: a `-wal` belonging to the
    OLD database, read alongside a NEW main file, describes pages that no longer
    exist.

    The sidecars are planted AFTER the conversion, not before. Planting them first
    made this test pass for the wrong reason: opening the live database to export
    it already clears stale sidecars, so the adoption cleanup could be deleted and
    the assertion still held (verified by mutation -- the first version of this
    test survived removal of the cleanup block, and the diagnosis showed the
    conversion step was what deleted them).
    """
    candidate = tmp_path / "data" / "state.db.enc-candidate"
    convert_plaintext_to_encrypted(live_db, candidate, KEY)

    # Plant AFTER the conversion, so only the adoption cleanup can remove them.
    wal = pathlib.Path(str(live_db) + "-wal")
    shm = pathlib.Path(str(live_db) + "-shm")
    wal.write_bytes(b"stale-wal")
    shm.write_bytes(b"stale-shm")
    assert wal.exists() and shm.exists(), "precondition: sidecars are planted"

    result = adopt_converted_database(
        live_db, candidate, KEY, "thoughts",
        caller_has_no_engine=True,
    )

    assert result["adopted"] is True, result
    assert not wal.exists(), "a stale -wal must not outlive the swap"
    assert not shm.exists(), "a stale -shm must not outlive the swap"
    assert encrypted_rows(live_db) == len(ROWS)


def test_the_leftover_sweep_removes_orphans_and_survives_a_stubborn_one(
    tmp_path: pathlib.Path,
) -> None:
    """Crash cleanup: leftovers are removed best-effort, and one failure is contained.

    A killed adoption leaves its candidate behind. Only the next start can sweep
    it, and one undeletable file must not stop the others being cleared (the same
    reasoning backup.py's restore sweep gives).
    """
    work = tmp_path / "data"
    work.mkdir()
    a = work / "state.db.enc-candidate"
    b = work / "state.db.enc-candidate-2"
    a.write_bytes(b"x")
    b.write_bytes(b"y")
    keep = work / "state.db"
    keep.write_bytes(b"live")

    swept = sweep_converted_leftovers(work, "state.db.enc-candidate*")

    assert set(swept) == {a.name, b.name}
    assert not a.exists() and not b.exists()
    assert keep.exists(), "the sweep must only touch conversion leftovers, never the live db"


def test_a_refused_swap_does_not_destroy_committed_wal_rows(
    tmp_path: pathlib.Path,
) -> None:
    """The sidecars must be deleted AFTER the swap, not before.

    Measured 2026-10-18: on Windows an open handle makes Path.replace raise
    PermissionError, so a swap attempted while the engine still has the database
    open is refused. That refusal is the SAFE outcome -- but only if nothing was
    already destroyed. Deleting the `-wal` first would throw away rows that were
    committed into it and never checkpointed, while the caller was told the
    adoption was merely "refused".

    This test holds an open handle so the swap must fail, with rows committed and
    uncheckpointed, and requires every row to still be readable afterwards.
    """
    live = tmp_path / "state.db"
    con = sqlite3.connect(str(live))
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE thoughts (id TEXT PRIMARY KEY, body TEXT NOT NULL)")
    con.executemany(
        "INSERT INTO thoughts (id, body) VALUES (?, ?)",
        [(f"base{i}", f"b{i}") for i in range(10)],
    )
    con.commit()
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.commit()
    con.close()

    # Commit more rows and KEEP the connection open: no checkpoint runs, so these
    # live only in the -wal, which is precisely what a premature delete loses.
    holder = sqlite3.connect(str(live))
    holder.execute("PRAGMA journal_mode=WAL")
    holder.executemany(
        "INSERT INTO thoughts (id, body) VALUES (?, ?)",
        [(f"wal{i}", f"w{i}") for i in range(5)],
    )
    holder.commit()
    wal = pathlib.Path(str(live) + "-wal")
    assert wal.exists(), "precondition: committed rows are sitting in the WAL"
    before = holder.execute("SELECT count(*) FROM thoughts").fetchone()[0]
    assert before == 15

    candidate = tmp_path / "state.db.enc-candidate"
    convert_plaintext_to_encrypted(live, candidate, KEY)

    result = adopt_converted_database(live, candidate, KEY, "thoughts", caller_has_no_engine=True)

    # The swap is expected to be refused while the handle is open (Windows) --
    # but whichever way it goes, committed data must survive.
    assert header_is_plaintext_sqlite(live), (
        "the live db must still be the original plaintext database here; "
        f"result={result}"
    )
    after = holder.execute("SELECT count(*) FROM thoughts").fetchone()[0]
    holder.close()
    assert after == before, (
        "a refused adoption must not lose committed rows; deleting the WAL before "
        f"the swap would drop them. before={before} after={after} result={result}"
    )


def test_successful_adoption_still_clears_stale_sidecars(
    live_db: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    """Moving the cleanup after the swap must not skip it on success.

    A `-wal` left beside the NEW main file describes pages of a database that no
    longer exists. Clearing it is still required; only the ORDER changed.
    """
    candidate = tmp_path / "data" / "state.db.enc-candidate"
    convert_plaintext_to_encrypted(live_db, candidate, KEY)
    # Plant after conversion, so only the success path can remove them.
    wal = pathlib.Path(str(live_db) + "-wal")
    shm = pathlib.Path(str(live_db) + "-shm")
    wal.write_bytes(b"stale-wal")
    shm.write_bytes(b"stale-shm")

    result = adopt_converted_database(
        live_db, candidate, KEY, "thoughts",
        caller_has_no_engine=True,
    )

    assert result["adopted"] is True, result
    assert not wal.exists() and not shm.exists(), (
        "a successful adoption must still drop the old database's sidecars"
    )
    assert "leftover_sidecars" not in result, (
        f"nothing should have been left behind: {result}"
    )
    assert encrypted_rows(live_db) == len(ROWS)


def test_adoption_refuses_unless_the_caller_states_there_is_no_engine(
    live_db: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    """The dangerous case is not an open handle -- it is an IDLE engine.

    Measured 2026-10-18, two engine states behave oppositely:

      * a connection checked OUT -> Path.replace raises PermissionError, so the
        swap is refused, the database is untouched, the connection keeps working.
      * an engine that merely EXISTS (nothing checked out) -> the replace SUCCEEDS
        and then the engine is permanently broken: create_engine decided
        plaintext-vs-encrypted when it was built, so its next query fails with
        "file is not a database".

    The second case is "succeeded but bricked", which is worse than a refusal, and
    a Windows file lock cannot catch it. So adoption demands an explicit statement
    from the caller; this test pins that withholding it is refused rather than
    silently performed.
    """
    candidate = tmp_path / "data" / "state.db.enc-candidate"
    convert_plaintext_to_encrypted(live_db, candidate, KEY)
    before = live_db.read_bytes()

    result = adopt_converted_database(
        live_db, candidate, KEY, "thoughts",
        caller_has_no_engine=False,
    )

    assert result["adopted"] is False, result
    assert "no engine" in str(result["reason"]), (
        f"the refusal must say why, got {result['reason']!r}"
    )
    assert header_is_plaintext_sqlite(live_db), "the live db must be untouched"
    assert live_db.read_bytes() == before, "byte-identical, not merely still plaintext"
    assert candidate.exists(), "refusing must not consume the candidate"


def test_the_refusal_happens_before_any_side_effect(
    live_db: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    """Order matters: the guard must fire before archiving or deleting anything.

    If the engine check ran after the rollback copy or the candidate deletion, a
    refused call would still leave litter (or destroy a good candidate). Assert the
    candidate survives and no rollback directory is created.
    """
    candidate = tmp_path / "data" / "state.db.enc-candidate"
    convert_plaintext_to_encrypted(live_db, candidate, KEY)
    rollback = tmp_path / "rollback-should-not-exist"

    result = adopt_converted_database(
        live_db, candidate, KEY, "thoughts",
        rollback_dir=rollback, caller_has_no_engine=False,
    )

    assert result["adopted"] is False
    assert candidate.exists(), "the candidate must survive a refusal"
    assert not rollback.exists(), (
        "a refusal must not create a rollback archive; the guard runs before it"
    )
