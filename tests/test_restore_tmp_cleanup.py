"""11.10 失败恢复的收尾：还原临时文件不得比还原活得更久。

`restore_backup` 的第 2 步会把备份完整复制成 ``state.db.restore-<id>.tmp``；
那是一个**整库副本**。若归档或替换失败，旧代码把它永久留在数据目录里——
没有成功的 replace 去消费它，没有失败路径去删它，用户看到一个来路不明的
数据库文件，既不敢删也不知道是什么。反复中断 → 反复累积，每次一个整库大小。

两道收尾、覆盖不同失败集合（spec §3.3）：

* 本进程内失败（归档错、替换错）→ ``restore_backup`` 的 try/finally 当场删；
* 进程被 kill / 断电 → finally 没有机会跑，下一次启动
  ``apply_pending_restore`` → ``sweep_restore_tmp`` 清扫。

用例形状说明：失败即清与启动清扫都走**生产入口** ``apply_pending_restore``
（app.py 的 open_store 调的就是它），不直接调内部函数自证。
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.config import resolve_paths
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store import backup as backup_mod
from sora.store.backup import (
    apply_pending_restore,
    create_backup,
    stage_restore,
)

# The on-disk shape under test, spelled out here on purpose: if the
# implementation ever renames the temporary, this file must notice instead of
# following along (the pattern is the anti-accident contract: state.db* 会连
# 活的库和它的 -wal/-shm 一起扫掉).
RESTORE_TMP_GLOB = "state.db.restore-*.tmp"


def _restore_temps(paths) -> list[Path]:
    return sorted(paths.data.glob(RESTORE_TMP_GLOB))


def _message_ids(paths) -> set[str]:
    conn = sqlite3.connect(str(paths.db_path))
    try:
        return {r[0] for r in conn.execute("SELECT id FROM messages").fetchall()}
    finally:
        conn.close()


async def _insert_message(engine, mid: str, when: datetime) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO messages (id, role, content, created_at) "
                "VALUES (:id, 'user', 'content', :ts)"
            ),
            {"id": mid, "ts": when.isoformat()},
        )


@pytest_asyncio.fixture
async def live_paths(tmp_path: Path):
    """迁移完成的库 + 一个早于 m2 的备份；返回 (paths, backup_id)。"""
    p = resolve_paths(data_dir=tmp_path / "data").ensure()
    engine = await create_engine(p.db_path)
    try:
        await apply_migrations(engine)
        now = datetime.now(UTC)
        await _insert_message(engine, "m1", now - timedelta(days=1))
        res = create_backup(p)
        await _insert_message(engine, "m2", now + timedelta(minutes=5))
    finally:
        await dispose_engine(engine)
    return p, res["backup_id"]


@pytest.fixture
def bare_paths(tmp_path: Path):
    """只有目录、没有库的数据根：清扫用例不需要真库。"""
    return resolve_paths(data_dir=tmp_path / "data").ensure()


async def test_failed_restore_removes_its_tmp(
    live_paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    """核心回归 1：还原中途失败 → 自己建的 .tmp 被删、活的库未被替换。

    失败点是第 2 步（归档活库，走 shutil.move）；不 monkeypatch 就没法在
    单进程里复现「写盘途中断掉」。
    """
    paths, backup_id = live_paths
    assert stage_restore(paths, backup_id, confirm_overwrite=True)["staged"] is True

    def boom(*args, **kwargs):
        raise OSError("simulated disk failure during archive")

    monkeypatch.setattr(backup_mod.shutil, "move", boom)
    applied = apply_pending_restore(paths)

    assert applied is not None
    assert applied["result"]["restored"] is False
    assert "pending restore failed" in applied["result"]["error"]
    # 收尾：整库副本没有留在数据目录里
    assert _restore_temps(paths) == []
    # 且这不是「悄悄换成备份内容」——活库原样，m2 还在
    assert _message_ids(paths) == {"m1", "m2"}
    # marker 照旧被消费（失败的还原不能砖掉之后每次启动）
    assert not (paths.backups / "pending-restore.json").exists()


async def test_successful_restore_leaves_no_tmp(live_paths) -> None:
    """成功路径不回归：替换消费掉 .tmp，回滚包在，清扫无事可报。"""
    paths, backup_id = live_paths
    assert stage_restore(paths, backup_id, confirm_overwrite=True)["staged"] is True

    applied = apply_pending_restore(paths)
    assert applied is not None
    assert applied["result"]["restored"] is True
    assert applied["cleaned"] == []
    assert Path(applied["result"]["rollback_dir"]).exists()
    assert _restore_temps(paths) == []
    # 备份内容生效：m2 不见了
    assert _message_ids(paths) == {"m1"}


def test_startup_sweep_removes_killed_restore_orphans(bare_paths) -> None:
    """核心回归 2：kill 掉的还原（无 marker、只有 .tmp）在下一次启动被清扫。"""
    paths = bare_paths
    a = paths.data / "state.db.restore-20261014T120000Z.tmp"
    b = paths.data / "state.db.restore-20261014T130000Z.tmp"
    a.write_bytes(b"orphan a")
    b.write_bytes(b"orphan b")

    applied = apply_pending_restore(paths)
    assert applied is not None
    assert applied["result"] is None  # 没有待办还原，清扫独立发生
    assert sorted(applied["cleaned"]) == [a.name, b.name]
    assert not a.exists()
    assert not b.exists()


def test_nothing_swept_and_nothing_pending_is_none(bare_paths) -> None:
    """无孤儿、无 pending → None（「无事发生」与「清扫了 0 个」不混淆）。"""
    assert apply_pending_restore(bare_paths) is None


def test_pending_without_orphans_reports_empty_cleaned(bare_paths) -> None:
    """有 pending、无孤儿 → cleaned 是空列表而不是 None。"""
    paths = bare_paths
    (paths.backups / "pending-restore.json").write_text(
        json.dumps({"backup_id": "missing"}), encoding="utf-8"
    )
    applied = apply_pending_restore(paths)
    assert applied is not None
    assert applied["cleaned"] == []
    assert applied["result"]["restored"] is False


def test_sweep_leaves_everything_else_alone(bare_paths) -> None:
    """清扫只认 state.db.restore-*.tmp：活的库、-wal/-shm、backups/、近似名全不动。"""
    paths = bare_paths
    db = paths.db_path
    db.write_bytes(b"live db bytes")
    wal = Path(str(db) + "-wal")
    shm = Path(str(db) + "-shm")
    wal.write_bytes(b"wal")
    shm.write_bytes(b"shm")
    # 名字像但不是本模块造的形状：必须原样留下
    near_miss_1 = paths.data / "state.db.restore-x.tmp.bak"
    near_miss_2 = paths.data / "state.db.backup.tmp"
    near_miss_3 = paths.data / "state.db.restore-x.tmpx"
    for f in (near_miss_1, near_miss_2, near_miss_3):
        f.write_bytes(b"near miss")
    backup_file = paths.backups / "state-20260101T000000Z.db"
    backup_file.write_bytes(b"backup bytes")
    orphan = paths.data / "state.db.restore-20260101T000000Z.tmp"
    orphan.write_bytes(b"orphan")

    applied = apply_pending_restore(paths)

    assert applied is not None
    assert applied["cleaned"] == [orphan.name]
    for survivor in (db, wal, shm, near_miss_1, near_miss_2, near_miss_3, backup_file):
        assert survivor.exists(), f"cleanup removed {survivor.name}"
    assert not orphan.exists()


@pytest.mark.skipif(os.name != "nt", reason="an open handle only blocks delete on Windows")
def test_undeletable_orphan_does_not_break_startup(bare_paths) -> None:
    """清扫是尽力而为：删不掉的跳过、不抛错、其余照删。"""
    paths = bare_paths
    stuck = paths.data / "state.db.restore-20260101T000000Z.tmp"
    other = paths.data / "state.db.restore-20260102T000000Z.tmp"
    stuck.write_bytes(b"held open")
    other.write_bytes(b"free")

    with stuck.open("rb"):
        applied = apply_pending_restore(paths)

    assert applied is not None
    assert applied["cleaned"] == [other.name]
    assert stuck.exists()
    assert not other.exists()
