from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.config import resolve_paths
from sora.continuity.lineage import LineageRegistry
from sora.continuity.migration import (
    accept_migration,
    prepare_migration,
    verify_migration_package,
)
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def device_a(tmp_path: Path):
    """Old device: migrated schema + lineage + one message + one object file."""
    paths = resolve_paths(data_dir=tmp_path / "deviceA" / "data").ensure()
    engine = await create_engine(paths.db_path)
    await apply_migrations(engine)
    lineage = LineageRegistry(engine)
    manifest = await lineage.ensure()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO messages (id, role, content, created_at) "
                "VALUES ('m1', 'user', '一起写的故事第一段', '2026-09-18T00:00:00+00:00')"
            )
        )
    obj = paths.objects / "plain" / "sha256" / "ab"
    obj.mkdir(parents=True, exist_ok=True)
    (obj / "abcd.txt").write_text("shared artifact", encoding="utf-8")
    yield paths, lineage, manifest
    await dispose_engine(engine)


def _fresh_device_b(tmp_path: Path):
    return resolve_paths(data_dir=tmp_path / "deviceB" / "data").ensure()


async def test_migration_round_trip(device_a, tmp_path: Path) -> None:
    paths_a, lineage_a, manifest_a = device_a
    prepared = await prepare_migration(paths_a, lineage_a, note="搬到新电脑")
    assert prepared["prepared"] is True
    package_dir = Path(prepared["package_dir"])
    token = prepared["handoff_token"]
    assert token
    # old instance declared quiescing; token never persisted
    assert (await lineage_a.manifest())["instance_state"] == "quiescing"
    stored = (package_dir / "migration.manifest.json").read_text(encoding="utf-8")
    assert token not in stored

    check = verify_migration_package(package_dir, token)
    assert check["ok"] is True
    assert check["lineage"]["lineage_id"] == manifest_a["lineage_id"]

    paths_b = _fresh_device_b(tmp_path)
    accepted = accept_migration(paths_b, package_dir, token, device_note="new pc")
    assert accepted["accepted"] is True
    assert accepted["lineage"]["lineage_id"] == manifest_a["lineage_id"]
    # new device becomes active writer with rotated epoch (spec §5)
    assert accepted["new_writer_epoch"] == manifest_a["writer_epoch"] + 1
    assert accepted["receipt"]["device_note"] == "new pc"

    engine_b = await create_engine(paths_b.db_path)
    try:
        await apply_migrations(engine_b)
        lineage_b = LineageRegistry(engine_b)
        manifest_b = await lineage_b.manifest()
        assert manifest_b["lineage_id"] == manifest_a["lineage_id"]
        assert manifest_b["branch_id"] == manifest_a["branch_id"]
        assert manifest_b["writer_epoch"] == manifest_a["writer_epoch"] + 1
        assert manifest_b["instance_state"] == "active"
        kinds = [h["kind"] for h in manifest_b["history"]]
        assert "handoff_receipt" in kinds
        from sqlalchemy import text as t

        async with engine_b.connect() as conn:
            n = (await conn.execute(t("SELECT COUNT(*) FROM messages"))).scalar_one()
        assert n == 1
    finally:
        await dispose_engine(engine_b)
    assert (paths_b.objects / "plain" / "sha256" / "ab" / "abcd.txt").exists()


async def test_wrong_token_refused(device_a, tmp_path: Path) -> None:
    paths_a, lineage_a, _ = device_a
    prepared = await prepare_migration(paths_a, lineage_a)
    package_dir = Path(prepared["package_dir"])
    check = verify_migration_package(package_dir, "wrong-token")
    assert check["ok"] is False
    assert "handoff token mismatch" in check["errors"]
    paths_b = _fresh_device_b(tmp_path)
    assert accept_migration(paths_b, package_dir, "wrong-token")["accepted"] is False
    assert not paths_b.db_path.exists()


async def test_tampered_package_refused(device_a, tmp_path: Path) -> None:
    paths_a, lineage_a, _ = device_a
    prepared = await prepare_migration(paths_a, lineage_a)
    package_dir = Path(prepared["package_dir"])
    token = prepared["handoff_token"]
    db = package_dir / "state.db"
    data = bytearray(db.read_bytes())
    data[-1] ^= 0xFF
    db.write_bytes(bytes(data))
    assert verify_migration_package(package_dir, token)["ok"] is False
    paths_b = _fresh_device_b(tmp_path)
    assert accept_migration(paths_b, package_dir, token)["accepted"] is False
    assert not paths_b.db_path.exists()


async def test_accept_refuses_existing_target(device_a, tmp_path: Path) -> None:
    paths_a, lineage_a, _ = device_a
    prepared = await prepare_migration(paths_a, lineage_a)
    package_dir = Path(prepared["package_dir"])
    token = prepared["handoff_token"]
    paths_b = _fresh_device_b(tmp_path)
    paths_b.data.mkdir(parents=True, exist_ok=True)
    paths_b.db_path.write_bytes(b"existing")
    out = accept_migration(paths_b, package_dir, token)
    assert out["accepted"] is False
    assert "already has a database" in out["error"]
    assert paths_b.db_path.read_bytes() == b"existing"


async def test_prepare_refused_when_not_active(device_a) -> None:
    paths_a, lineage_a, _ = device_a
    await prepare_migration(paths_a, lineage_a)
    second = await prepare_migration(paths_a, lineage_a)
    assert second["prepared"] is False
    assert "quiescing" in second["error"]


async def test_retire_marks_state_and_history(device_a) -> None:
    paths_a, lineage_a, _ = device_a
    await prepare_migration(paths_a, lineage_a, note="handoff")
    retired = await lineage_a.set_instance_state("retired", reason="new device confirmed")
    assert retired["instance_state"] == "retired"
    kinds = [(h["kind"], h["to"]) for h in retired["history"] if h["kind"] == "instance_state"]
    assert ("instance_state", "retired") in kinds
    with pytest.raises(ValueError):
        await lineage_a.set_instance_state("bogus")


def test_object_copy_preserved(device_a) -> None:
    """Package source check: objects tree is present pre-migration (spec §12)."""
    paths_a, _, _ = device_a
    assert (paths_a.objects / "plain" / "sha256" / "ab" / "abcd.txt").exists()
