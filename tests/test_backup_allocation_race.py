"""Backup name allocation must be atomic, not check-then-act.

Round 25 made backup ids unique by checking whether a name existed and then using it.
That is a check-then-act race. Since round 22 the IPC handler runs create_backup in a
worker thread, so two commands really can allocate concurrently - and they did:
32 concurrent create_backup calls produced only 9 files, because several threads were
handed the same id and overwrote each other.

The fix holds a lock across allocation and creates a placeholder so the next caller
sees the name as taken. These tests drive the concurrency through the same
asyncio.to_thread path the handler uses.
"""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest_asyncio

from sora.config import resolve_paths
from sora.store.backup import create_backup, list_backups, verify_backup


@pytest_asyncio.fixture
async def paths(tmp_path: Path):
    paths = resolve_paths(data_dir=tmp_path / "data").ensure()
    paths.data.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(paths.db_path))
    try:
        conn.execute("CREATE TABLE messages (id TEXT PRIMARY KEY, content TEXT)")
        conn.execute("INSERT INTO messages (id, content) VALUES ('m', 'x')")
        conn.commit()
    finally:
        conn.close()
    yield paths


async def test_concurrent_backups_all_survive(paths) -> None:
    """32 concurrent backups must produce 32 distinct, addressable backups."""
    results = await asyncio.gather(
        *(asyncio.to_thread(create_backup, paths) for _ in range(32)),
        return_exceptions=True,
    )
    errors = [r for r in results if isinstance(r, BaseException)]
    assert errors == [], errors
    ids = [r["backup_id"] for r in results]  # type: ignore[index]

    assert len(set(ids)) == 32, f"{len(set(ids))} distinct ids for 32 calls"
    assert len(list(paths.backups.glob("state-*.db"))) == 32
    assert len(list(paths.backups.glob("state-*.manifest.json"))) == 32
    assert len(list_backups(paths, limit=500)) == 32


async def test_every_concurrent_backup_is_individually_valid(paths) -> None:
    """Each id must resolve to its own complete database, not a clobbered one."""
    results = await asyncio.gather(
        *(asyncio.to_thread(create_backup, paths) for _ in range(12))
    )
    for result in results:
        check = await asyncio.to_thread(verify_backup, paths, result["backup_id"])
        assert check.get("ok") is True, (result["backup_id"], check)
        db_file = paths.backups / Path(result["database_path"]).name
        conn = sqlite3.connect(f"file:{db_file.as_posix()}?mode=ro", uri=True)
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            conn.close()
        assert integrity == "ok", db_file.name


async def test_concurrent_rollback_directories_do_not_share(paths) -> None:
    """Two restores in the same second must not share a rollback pack."""
    from sora.store.backup import restore_backup

    first = await asyncio.to_thread(create_backup, paths)
    second = await asyncio.to_thread(create_backup, paths)

    # restore_backup is file-level and takes no engine; run them one after another
    # but within the same second to exercise the same allocation path.
    await asyncio.to_thread(restore_backup, paths, first["backup_id"])
    await asyncio.to_thread(restore_backup, paths, second["backup_id"])

    packs = sorted(paths.backups.glob("rollback-*"))
    assert len(packs) == 2, f"restores shared a rollback pack: {packs}"
    for pack in packs:
        assert (pack / "state.db").exists(), pack


async def test_no_empty_manifest_placeholder_is_left_behind(paths) -> None:
    """The placeholder used for atomic allocation must be overwritten."""
    await asyncio.gather(*(asyncio.to_thread(create_backup, paths) for _ in range(8)))
    for manifest in paths.backups.glob("*.manifest.json"):
        text = manifest.read_text(encoding="utf-8")
        assert text.strip(), f"{manifest.name} is still the empty placeholder"
        assert '"backup_id"' in text, manifest.name
