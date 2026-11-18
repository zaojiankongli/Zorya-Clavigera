from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.config import resolve_paths
from sora.continuity.lineage import LineageRegistry
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.backup import (
    apply_pending_restore,
    create_backup,
    list_backups,
    open_backup_read_only,
    restore_backup,
    stage_restore,
    verify_backup,
)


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


async def _insert_message(engine, mid: str, when: datetime) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO messages (id, role, content, created_at) "
                "VALUES (:id, 'user', 'content', :ts)"
            ),
            {"id": mid, "ts": when.isoformat()},
        )


async def _insert_event(engine, eid: str, when: datetime) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO events (id, kind, occurred_at, recorded_at, source, payload) "
                "VALUES (:id, 'test', :ts, :ts, 'test', '{}')"
            ),
            {"id": eid, "ts": when.isoformat()},
        )


async def test_backup_manifest_carries_lineage(tmp_path: Path) -> None:
    paths = resolve_paths(data_dir=tmp_path / "data_l").ensure()
    engine = await create_engine(paths.db_path)
    try:
        await apply_migrations(engine)
        reg = LineageRegistry(engine)
        m = await reg.ensure()
        res = create_backup(paths)
        man = json.loads(Path(res["manifest_path"]).read_text(encoding="utf-8"))
        assert man["lineage"]["lineage_id"] == m["lineage_id"]
        assert man["lineage"]["branch_id"] == m["branch_id"]
    finally:
        await dispose_engine(engine)


async def test_stage_requires_confirmation_when_live_newer(tmp_path: Path) -> None:
    paths = resolve_paths(data_dir=tmp_path / "data_c").ensure()
    engine = await create_engine(paths.db_path)
    try:
        await apply_migrations(engine)
        await LineageRegistry(engine).ensure()
        now = datetime.now(UTC)
        await _insert_message(engine, "m1", now - timedelta(days=1))
        res = create_backup(paths)
        await _insert_message(engine, "m2", now + timedelta(minutes=5))
        await _insert_event(engine, "e1", now + timedelta(minutes=6))
        refused = stage_restore(paths, res["backup_id"])
        assert refused["staged"] is False
        assert refused["requires_confirmation"] is True
        assert refused["newer_content"]["messages"] == 1
        assert refused["newer_content"]["events"] == 1
        staged = stage_restore(paths, res["backup_id"], confirm_overwrite=True)
        assert staged["staged"] is True
        assert staged["restart_required"] is True
        assert (paths.backups / "pending-restore.json").exists()
    finally:
        await dispose_engine(engine)


async def test_restore_replaces_state_and_archives_rollback(tmp_path: Path) -> None:
    paths = resolve_paths(data_dir=tmp_path / "data_r").ensure()
    engine = await create_engine(paths.db_path)
    try:
        await apply_migrations(engine)
        await LineageRegistry(engine).ensure()
        now = datetime.now(UTC)
        await _insert_message(engine, "m1", now - timedelta(days=1))
        res = create_backup(paths)
        await _insert_message(engine, "m2", now + timedelta(minutes=5))
        staged = stage_restore(paths, res["backup_id"], confirm_overwrite=True)
        assert staged["staged"] is True
    finally:
        await dispose_engine(engine)

    applied = apply_pending_restore(paths)
    assert applied is not None
    assert applied["result"]["restored"] is True
    rollback_dir = Path(applied["result"]["rollback_dir"])
    assert (rollback_dir / paths.db_path.name).exists()
    # pending marker consumed
    assert not (paths.backups / "pending-restore.json").exists()

    conn = sqlite3.connect(str(paths.db_path))
    try:
        ids = {r[0] for r in conn.execute("SELECT id FROM messages").fetchall()}
        assert ids == {"m1"}
        epoch = conn.execute(
            "SELECT value FROM app_meta WHERE key = 'lineage.writer_epoch'"
        ).fetchone()[0]
        assert int(epoch) == 2
    finally:
        conn.close()
    rb = sqlite3.connect(str(rollback_dir / paths.db_path.name))
    try:
        ids = {r[0] for r in rb.execute("SELECT id FROM messages").fetchall()}
        assert ids == {"m1", "m2"}
    finally:
        rb.close()

    # engine reopens cleanly on the restored db
    engine2 = await create_engine(paths.db_path)
    try:
        applied_migrations = await apply_migrations(engine2)
        assert applied_migrations == []
    finally:
        await dispose_engine(engine2)


async def test_restore_refuses_corrupt_backup(paths) -> None:
    res = create_backup(paths)
    Path(res["database_path"]).write_bytes(b"corrupted")
    out = restore_backup(paths, res["backup_id"])
    assert out["restored"] is False
    assert "verification failed" in out["error"]
    staged = stage_restore(paths, res["backup_id"])
    assert staged["staged"] is False


async def test_apply_pending_consumes_broken_request(paths) -> None:
    (paths.backups / "pending-restore.json").write_text(
        json.dumps({"backup_id": "nope"}), encoding="utf-8"
    )
    out = apply_pending_restore(paths)
    assert out is not None
    assert out["result"]["restored"] is False
    assert not (paths.backups / "pending-restore.json").exists()


async def test_inspect_is_read_only(paths) -> None:
    res = create_backup(paths)
    db = Path(res["database_path"])
    before = db.read_bytes()
    info = open_backup_read_only(paths, res["backup_id"])
    assert info["ok"] is True
    assert info["read_only"] is True
    assert info["hash_ok"] is True
    assert info["counts"]["messages"] == 0
    assert info["counts"]["episodes"] == 0
    assert db.read_bytes() == before
    uri = f"file:{db.as_posix()}?mode=ro"
    ro = sqlite3.connect(uri, uri=True)
    try:
        try:
            ro.execute("INSERT INTO messages (id, role, content, created_at) "
                       "VALUES ('x', 'user', 'c', 't')")
            ro.commit()
            raised = False
        except sqlite3.OperationalError:
            raised = True
        assert raised is True
    finally:
        ro.close()


async def test_inspect_missing_backup(paths) -> None:
    assert open_backup_read_only(paths, "missing")["ok"] is False

async def _backup_with_unreadable_epoch(paths):
    """一条读不出数字的 epoch：换库之后账那一步必然转不动。"""

    engine = await create_engine(paths.db_path)
    try:
        await LineageRegistry(engine).ensure()
    finally:
        await dispose_engine(engine)
    conn = sqlite3.connect(str(paths.db_path))
    try:
        conn.execute(
            "UPDATE app_meta SET value = 'not-a-number' "
            "WHERE key = 'lineage.writer_epoch'"
        )
        conn.commit()
    finally:
        conn.close()
    return create_backup(paths)


async def test_an_unrotatable_epoch_does_not_report_the_restore_as_failed(paths) -> None:
    """换库已经完成时，账面上的 epoch 转不动不该把还原说成失败。"""

    res = await _backup_with_unreadable_epoch(paths)
    out = restore_backup(paths, res["backup_id"])
    assert out["restored"] is True, "换库完成了，不能报失败"
    assert out["epoch_rotated"] is False
    assert "writer epoch not rotated" in (out["warning"] or "")
    assert paths.db_path.exists()


async def test_pending_restore_with_an_unrotatable_epoch_still_completes(paths) -> None:
    """开机那条路也不能因为账转不动就崩：还原完成，标记消费掉。"""

    res = await _backup_with_unreadable_epoch(paths)
    stage_restore(paths, res["backup_id"], confirm_overwrite=True)
    out = apply_pending_restore(paths)
    assert out is not None
    assert out["result"]["restored"] is True
    assert out["result"]["epoch_rotated"] is False
    assert not (paths.backups / "pending-restore.json").exists(), "标记没有消费掉"

async def test_backup_and_restore_carry_independent_memory(paths) -> None:
    memory_db = paths.data / "memory-independent.db"
    conn = sqlite3.connect(memory_db)
    conn.execute(
        "CREATE TABLE memory_items (id TEXT PRIMARY KEY, narrative TEXT)"
    )
    conn.execute("INSERT INTO memory_items VALUES ('m1', '用户喜欢茶')")
    conn.commit()
    conn.close()

    res = create_backup(paths)
    manifest = json.loads(
        (paths.backups / f"state-{res['backup_id']}.manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert str(manifest["memory_database_file"]).startswith("memory-independent-")
    v = verify_backup(paths, res["backup_id"])
    assert v["ok"] is True
    assert v["memory_ok"] is True

    memory_db.unlink()
    restored = restore_backup(paths, res["backup_id"])
    assert restored["restored"] is True
    assert restored["memory_restored"] is True
    conn = sqlite3.connect(memory_db)
    try:
        rows = conn.execute("SELECT narrative FROM memory_items").fetchall()
    finally:
        conn.close()
    assert rows == [("用户喜欢茶",)]

async def test_backup_restores_encrypted_memory_file(paths) -> None:
    from sora.memory.contract import MemoryCandidate
    from sora.memory.providers.independent.provider import IndependentMemoryProvider

    memory_db = paths.data / "memory-independent.db"
    memory_enc = Path(str(memory_db) + ".enc")
    key = b"k" * 32
    provider = IndependentMemoryProvider(memory_db, vault_key=key)
    await provider.open()
    await provider.remember(
        MemoryCandidate(
            type="fact",
            scope="private",
            privacy="private",
            claim={
                "subject": "用户",
                "predicate": "喜欢",
                "object": "茶",
                "value": "茶",
            },
            narrative="用户喜欢茶",
            source="test",
            confidence=0.9,
        )
    )
    await provider.close()
    assert memory_enc.exists()
    assert not memory_db.exists()

    res = create_backup(paths)
    manifest = json.loads(
        (paths.backups / f"state-{res['backup_id']}.manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert str(manifest["memory_database_file"]).endswith(".enc")
    assert verify_backup(paths, res["backup_id"])["memory_ok"] is True

    memory_enc.unlink()
    restored = restore_backup(paths, res["backup_id"])
    assert restored["memory_restored"] is True
    assert memory_enc.exists()

    reopened = IndependentMemoryProvider(memory_db, vault_key=key)
    await reopened.open()
    assert (await reopened.stats()).items == 1
    await reopened.close()
