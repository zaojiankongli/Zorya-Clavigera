from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.config import resolve_paths
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.backup import create_backup, list_backups, verify_backup


@pytest_asyncio.fixture
async def paths(tmp_path: Path):
    p = resolve_paths(data_dir=tmp_path / "data").ensure()
    engine = await create_engine(p.db_path)
    await apply_migrations(engine)
    await dispose_engine(engine)
    return p


async def test_create_verify_backup(paths) -> None:
    res = create_backup(paths)
    assert Path(res["database_path"]).exists()
    v = verify_backup(paths, res["backup_id"])
    assert v["ok"] is True
    items = list_backups(paths)
    assert any(i["backup_id"] == res["backup_id"] for i in items)
    assert (
        "vault" in items[-1].get("note", "").lower() or "vault" in items[0].get("note", "").lower()
    )


async def test_verify_detects_corruption(paths) -> None:
    res = create_backup(paths)
    Path(res["database_path"]).write_bytes(b"corrupted")
    v = verify_backup(paths, res["backup_id"])
    assert v["ok"] is False
