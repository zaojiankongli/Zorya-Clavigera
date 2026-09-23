"""Backup listing must be bounded and newest-first.

Backups are never pruned, so the directory grows with every manual backup. The
settings panel lists them, so the listing must not scale with the number of
backups: measured 1.67 ms at 10, 24.98 ms at 200 and 79.30 ms at 1000 before the
limit, because every manifest was read and parsed.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sora.config import resolve_paths
from sora.store.backup import DEFAULT_BACKUP_LIST_LIMIT, list_backups
from sora.store.db import MIGRATION_IDS


def _write_manifests(paths, count: int) -> None:
    paths.backups.mkdir(parents=True, exist_ok=True)
    for i in range(count):
        manifest = {
            "backup_id": f"20260101T0000{i:03d}Z",
            "created_at": "2026-01-01T00:00:00+00:00",
            "core_version": "0.1.1",
            "database_file": f"state-{i:03d}.db",
            "database_hash": "0" * 64,
            "data_dir": str(paths.data),
            "migrations_expected": list(MIGRATION_IDS),
        }
        (paths.backups / f"state-{i:03d}.manifest.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )


@pytest.fixture
def paths(tmp_path: Path):
    return resolve_paths(data_dir=tmp_path / "data").ensure()


def test_list_is_bounded_and_newest_first(paths) -> None:
    _write_manifests(paths, 300)
    listed = list_backups(paths)
    assert len(listed) == DEFAULT_BACKUP_LIST_LIMIT
    # Newest first: the highest timestamp is present, the lowest is not.
    assert listed[0]["backup_id"] == "20260101T0000299Z"
    assert listed[-1]["backup_id"] == "20260101T0000250Z"
    ids = [item["backup_id"] for item in listed]
    assert ids == sorted(ids, reverse=True)


def test_list_honours_an_explicit_limit(paths) -> None:
    _write_manifests(paths, 40)
    assert len(list_backups(paths, limit=5)) == 5
    assert len(list_backups(paths, limit=500)) == 40


@pytest.mark.parametrize("bad", [0, -3, 10**9, "nonsense", None])
def test_list_clamps_invalid_limits(paths, bad) -> None:
    _write_manifests(paths, 80)
    listed = list_backups(paths, limit=bad)  # type: ignore[arg-type]
    assert 1 <= len(listed) <= 500


def test_list_payload_size_does_not_grow_with_backup_count(paths) -> None:
    """The returned entry count must be the same at 60 and 600 backups."""
    sizes = []
    for count in (60, 600):
        for man in paths.backups.glob("*.manifest.json"):
            man.unlink()
        _write_manifests(paths, count)
        sizes.append(len(list_backups(paths)))
    assert sizes[0] == sizes[1] == DEFAULT_BACKUP_LIST_LIMIT, sizes


def test_list_skips_corrupt_manifests(paths) -> None:
    """A truncated manifest must not break the whole listing."""
    _write_manifests(paths, 5)
    (paths.backups / "state-999.manifest.json").write_text("{not json", encoding="utf-8")
    listed = list_backups(paths)
    assert len(listed) == 5
