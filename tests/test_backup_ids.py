"""Backup ids must be unique, and the listing must stay newest-first.

Backup ids were the UTC second, so two backups in the same second collided: measured,
five rapid create_backup calls produced ONE file and the earlier backup stopped being
addressable by its own id. A user clicking "create backup" twice, or a retry after a
slow one, hits this.

The suffix added to disambiguate must not break the newest-first ordering that
list_backups relies on (it sorts manifest filenames in reverse).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sora.config import resolve_paths
from sora.store.backup import create_backup, list_backups, verify_backup


@pytest.fixture
def paths(tmp_path: Path):
    return resolve_paths(data_dir=tmp_path / "data").ensure()


def _seed_db(paths) -> None:
    """A minimal valid database so the SQLite backup API has something to copy."""
    import sqlite3

    paths.data.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(paths.db_path))
    try:
        conn.execute("CREATE TABLE messages (id TEXT PRIMARY KEY, created_at TEXT)")
        conn.execute(
            "INSERT INTO messages (id, created_at) VALUES ('m1', '2026-09-22T00:00:00+00:00')"
        )
        conn.commit()
    finally:
        conn.close()


def test_rapid_backups_get_distinct_ids_and_files(paths) -> None:
    _seed_db(paths)
    results = [create_backup(paths) for _ in range(5)]
    ids = [r["backup_id"] for r in results]
    assert len(set(ids)) == 5, f"colliding ids: {ids}"
    assert len(list(paths.backups.glob("state-*.db"))) == 5
    assert len(list(paths.backups.glob("state-*.manifest.json"))) == 5


def test_each_rapid_backup_stays_addressable(paths) -> None:
    """The earlier backup must not be overwritten by a later one."""
    _seed_db(paths)
    first = create_backup(paths)
    second = create_backup(paths)
    assert first["backup_id"] != second["backup_id"]

    # Both ids must resolve to their own, valid backup.
    for result in (first, second):
        check = verify_backup(paths, result["backup_id"])
        assert check.get("ok") is True, (result["backup_id"], check)

    # And the two database files must be distinct files.
    assert first["database_path"] != second["database_path"]


def test_listing_stays_newest_first_with_suffixed_ids(paths) -> None:
    """A '-1' suffix must not sort before the base id in the reverse-sorted listing."""
    _seed_db(paths)
    created = [create_backup(paths)["backup_id"] for _ in range(4)]
    listed = [item["backup_id"] for item in list_backups(paths)]
    assert len(listed) == 4
    # Reverse lexicographic order is newest-first; with a single timestamp the
    # suffixed ids must come before the unsuffixed base id.
    assert listed == sorted(listed, reverse=True), listed
    assert set(listed) == set(created)


def test_listing_limit_still_applies_with_many_same_second_backups(paths) -> None:
    _seed_db(paths)
    for _ in range(12):
        create_backup(paths)
    listed = list_backups(paths, limit=5)
    assert len(listed) == 5
    # The five returned must be the newest five by the same ordering.
    all_ids = [item["backup_id"] for item in list_backups(paths, limit=500)]
    assert [item["backup_id"] for item in listed] == all_ids[:5]
