"""Two restores in the same second must not share a rollback pack.

A rollback pack is the user's only way back after a restore. The directory name was
the UTC second, so two restores within one second shared it and the second restore's
archive overwrote the first pack's database - measured: two restores produced ONE
rollback directory.

The same second-resolution naming is used for migration packages.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from sora.config import resolve_paths
from sora.store.backup import create_backup, restore_backup


@pytest.fixture
def paths(tmp_path: Path):
    return resolve_paths(data_dir=tmp_path / "data").ensure()


def _seed(paths, marker: str) -> None:
    paths.data.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(paths.db_path))
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS messages (id TEXT PRIMARY KEY, content TEXT)")
        conn.execute("INSERT OR REPLACE INTO messages (id, content) VALUES ('m', ?)", (marker,))
        conn.commit()
    finally:
        conn.close()


def _current(paths) -> str:
    conn = sqlite3.connect(str(paths.db_path))
    try:
        return str(conn.execute("SELECT content FROM messages WHERE id='m'").fetchone()[0])
    finally:
        conn.close()


def test_two_restores_produce_two_rollback_packs(paths) -> None:
    _seed(paths, "first")
    b1 = create_backup(paths)
    _seed(paths, "second")
    b2 = create_backup(paths)

    restore_backup(paths, b1["backup_id"])
    assert _current(paths) == "first"
    restore_backup(paths, b2["backup_id"])
    assert _current(paths) == "second"

    rollbacks = sorted(paths.backups.glob("rollback-*"))
    assert len(rollbacks) == 2, f"restores shared a rollback pack: {rollbacks}"
    # Each pack must hold its own archived database, not a shared one.
    for pack in rollbacks:
        names = {p.name for p in pack.iterdir()}
        assert "state.db" in names, (pack, names)
        assert "rollback.manifest.json" in names, (pack, names)


def test_rollback_pack_records_the_pre_restore_content(paths) -> None:
    """The pack must hold the database as it was BEFORE that restore."""
    _seed(paths, "before-restore")
    backup = create_backup(paths)
    _seed(paths, "after-backup")
    restore_backup(paths, backup["backup_id"])

    packs = sorted(paths.backups.glob("rollback-*"))
    assert len(packs) == 1, packs
    archived = packs[0] / "state.db"
    assert archived.exists()
    conn = sqlite3.connect(f"file:{archived.as_posix()}?mode=ro", uri=True)
    try:
        content = conn.execute("SELECT content FROM messages WHERE id='m'").fetchone()[0]
    finally:
        conn.close()
    # The pre-restore content was "after-backup".
    assert content == "after-backup", content


def test_backup_ids_stay_unique_across_rapid_calls(paths) -> None:
    """Regression for round 25: five rapid backups must be five files."""
    _seed(paths, "x")
    ids = [create_backup(paths)["backup_id"] for _ in range(5)]
    assert len(set(ids)) == 5, ids
    assert len(list(paths.backups.glob("state-*.db"))) == 5
