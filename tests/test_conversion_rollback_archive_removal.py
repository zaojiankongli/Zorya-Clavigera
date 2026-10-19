"""P-02 decision (2026-10-19): the plaintext rollback archive is short-lived.

Measured before the decision (probe_conversion_rollback_archive.py): after a real
conversion the disk still held `backups/conversion-rollback/state.db` -- the whole
pre-conversion database, PLAINTEXT, 1,015,808 B, 237 tables readable without a key,
single fixed name, and zero mentions in the shell. The conversion had just been
asked for *because the user wants the database encrypted*, so a readable copy left
behind voids the promise; option A (a notice) only told the user about it.

The decision taken here: the archive stays ONLY as long as the swap needs it.

  * it is created before the swap and still exists if the swap fails (that is the
    way back that made the swap safe to attempt);
  * it is deleted in-process immediately after the swap and the stale-sidecar
    cleanup succeed;
  * a process killed between those two steps leaves it on disk, and the next start
    sweeps it -- but only after proving the live database is encrypted AND the key
    opens it, because that is the only state in which the copy is unnecessary;
  * while the live database is still plaintext (conversion did not land), the copy
    is kept: it is the way back from a failed attempt.

Deleting is not "losing a backup": nothing else in the product reads this file, and
the encrypted database was verified readable through its key BEFORE the swap. What
the user loses is exactly what they asked to lose -- a plaintext copy of their data.
"""

from __future__ import annotations

import json
import pathlib

import pytest
import pytest_asyncio

from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.backup import (
    CONVERSION_ROLLBACK_DIR,
    apply_pending_conversion,
    stage_conversion,
    sweep_conversion_rollback_archive,
)
from sora.store.sqlcipher_driver import (
    adopt_converted_database,
    convert_plaintext_to_encrypted,
    driver_available,
    header_is_plaintext_sqlite,
)

pytestmark = pytest.mark.skipif(
    not driver_available(), reason="sqlcipher3 is needed for a real conversion"
)

KEY = "rollback-archive-removal-key-0123"
WRONG_KEY = "rollback-archive-removal-key-wrong"


@pytest_asyncio.fixture
async def paths(tmp_path: pathlib.Path):
    from sora.config import resolve_paths

    resolved = resolve_paths(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    resolved.root.mkdir(parents=True, exist_ok=True)
    resolved.backups.mkdir(parents=True, exist_ok=True)
    engine = await create_engine(resolved.db_path)
    try:
        await apply_migrations(engine)
    finally:
        await dispose_engine(engine)
    return resolved


def archive_files(paths) -> list[pathlib.Path]:  # noqa: ANN001 - AppPaths
    directory = paths.backups / CONVERSION_ROLLBACK_DIR
    if not directory.is_dir():
        return []
    return sorted(p for p in directory.iterdir() if p.is_file())


def _plant_leftover(paths, plaintext_bytes: bytes) -> pathlib.Path:  # noqa: ANN001
    """A crash leftover: the plaintext copy is on disk, the live db is encrypted."""
    directory = paths.backups / CONVERSION_ROLLBACK_DIR
    directory.mkdir(parents=True, exist_ok=True)
    planted = directory / paths.db_path.name
    planted.write_bytes(plaintext_bytes)
    return planted


def _encrypt_live_db(paths) -> None:  # noqa: ANN001
    """Replace the live database with an encrypted copy, as a real adoption does."""
    candidate = paths.data / (paths.db_path.name + ".enc-candidate")
    convert_plaintext_to_encrypted(paths.db_path, candidate, KEY)
    candidate.replace(paths.db_path)
    for suffix in ("-wal", "-shm"):
        pathlib.Path(str(paths.db_path) + suffix).unlink(missing_ok=True)


async def test_a_real_conversion_leaves_no_plaintext_copy(paths) -> None:  # noqa: ANN001
    """The decision, measured end to end through the boot-time conversion path."""
    stage_conversion(paths, confirm_plaintext_expiry=True)
    applied = apply_pending_conversion(paths, KEY)

    assert applied is not None
    result = applied["result"]
    assert result["converted"] is True, result
    assert not header_is_plaintext_sqlite(paths.db_path), "precondition: it converted"
    assert archive_files(paths) == [], (
        "a plaintext copy of the database must not survive the conversion; the "
        f"archive still holds {archive_files(paths)}"
    )
    assert result.get("rollback_archives_removed") == [], (
        "the in-process delete already removed it, so the sweep has nothing left to do"
    )


def test_the_archive_is_deleted_right_after_the_swap(paths) -> None:  # noqa: ANN001
    """The normal path, without going through staging."""
    candidate = paths.data / (paths.db_path.name + ".enc-candidate")
    convert_plaintext_to_encrypted(paths.db_path, candidate, KEY)

    result = adopt_converted_database(
        paths.db_path,
        candidate,
        KEY,
        "app_meta",
        rollback_dir=paths.backups / CONVERSION_ROLLBACK_DIR,
        caller_has_no_engine=True,
    )

    assert result["adopted"] is True, result
    assert result["rollback_archive_removed"] is True
    assert archive_files(paths) == []


def test_keeping_the_archive_is_opt_in(paths) -> None:  # noqa: ANN001
    """The diagnostic switch the completeness tests use, pinned as opt-in only."""
    candidate = paths.data / (paths.db_path.name + ".enc-candidate")
    convert_plaintext_to_encrypted(paths.db_path, candidate, KEY)

    result = adopt_converted_database(
        paths.db_path,
        candidate,
        KEY,
        "app_meta",
        rollback_dir=paths.backups / CONVERSION_ROLLBACK_DIR,
        caller_has_no_engine=True,
        keep_rollback_archive=True,
    )

    assert result["adopted"] is True, result
    assert "rollback_archive_removed" not in result
    kept = archive_files(paths)
    assert len(kept) == 1 and header_is_plaintext_sqlite(kept[0])


def test_a_crash_between_swap_and_delete_is_swept_on_the_next_start(paths) -> None:  # noqa: ANN001
    """Killed after the swap: the copy is on disk and no longer needed."""
    plaintext_before = paths.db_path.read_bytes()
    _encrypt_live_db(paths)
    planted = _plant_leftover(paths, plaintext_before)
    assert header_is_plaintext_sqlite(planted), "precondition: the leftover is readable"

    removed = sweep_conversion_rollback_archive(paths, KEY)

    assert removed == [planted.name]
    assert not planted.exists()


def test_the_sweep_keeps_the_copy_while_the_database_is_still_plaintext(paths) -> None:  # noqa: ANN001
    """A conversion that did not land still needs its way back."""
    planted = _plant_leftover(paths, paths.db_path.read_bytes())

    assert sweep_conversion_rollback_archive(paths, KEY) == []
    assert planted.exists()


def test_the_sweep_keeps_the_copy_when_the_key_does_not_open_the_database(paths) -> None:  # noqa: ANN001
    """Deleting on an unproven database would destroy the only readable copy."""
    plaintext_before = paths.db_path.read_bytes()
    _encrypt_live_db(paths)
    planted = _plant_leftover(paths, plaintext_before)

    assert sweep_conversion_rollback_archive(paths, WRONG_KEY) == []
    assert planted.exists()


def test_nothing_else_is_touched_by_the_sweep(paths) -> None:  # noqa: ANN001
    """The sweep is scoped to the conversion archive directory."""
    plaintext_before = paths.db_path.read_bytes()
    _encrypt_live_db(paths)
    planted = _plant_leftover(paths, plaintext_before)
    unrelated = paths.backups / "keep-me.json"
    unrelated.write_text(json.dumps({"why": "not an archive"}), encoding="utf-8")

    sweep_conversion_rollback_archive(paths, KEY)

    assert not planted.exists()
    assert unrelated.exists(), "the sweep must not reach outside its directory"


def test_the_shell_notice_has_nothing_to_report_after_a_conversion(paths) -> None:  # noqa: ANN001
    """Option A's notice becomes moot once there is no archive left to describe."""
    from sora.ipc.handlers.continuity import conversion_rollback_status

    stage_conversion(paths, confirm_plaintext_expiry=True)
    applied = apply_pending_conversion(paths, KEY)
    assert applied is not None and applied["result"]["converted"] is True

    status = conversion_rollback_status(paths)

    assert not status.get("exists"), status


def test_the_sweep_is_used_synchronously_from_the_conversion_path() -> None:
    """The sweep must be called where the crash window can be observed: boot."""
    import inspect

    from sora.store import backup

    source = inspect.getsource(backup.apply_pending_conversion)
    assert "sweep_conversion_rollback_archive(paths, key)" in source
