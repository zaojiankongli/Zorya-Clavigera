from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text

from sora.config import resolve_paths
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.backup import open_backup_read_only, verify_backup
from sora.store.upgrade import run_upgrade_drill


def _step(report: dict[str, Any], name: str) -> dict[str, Any]:
    return next(s for s in report["steps"] if s["step"] == name)


async def test_upgrade_drill_on_fresh_dir(tmp_path: Path) -> None:
    """Fresh dir: init+seed -> integrity -> snapshot -> replay -> probe -> verify."""
    data_dir = tmp_path / "data"
    report = await run_upgrade_drill(data_dir)
    assert report["overall"] is True
    assert report["backup_id"]
    assert [s["step"] for s in report["steps"]] == [
        "init_db",
        "integrity_check",
        "create_backup",
        "replay_migrations",
        "health_probe",
        "verify_backup",
    ]
    assert all(s["ok"] for s in report["steps"])
    assert _step(report, "init_db")["detail"]["initialized"] is True
    assert _step(report, "integrity_check")["detail"]["result"] == "ok"
    # 当前迁移幂等：重放 applied 应为空列表
    assert _step(report, "replay_migrations")["detail"]["applied"] == []
    assert _step(report, "replay_migrations")["detail"]["idempotent_replay"] is True
    assert _step(report, "health_probe")["detail"]["healthy"] is True

    paths = resolve_paths(data_dir=data_dir)
    v = verify_backup(paths, report["backup_id"])
    assert v["ok"] is True
    # 快照里能读到种子消息，证明备份内容完整
    info = open_backup_read_only(paths, report["backup_id"])
    assert info["ok"] is True
    assert info["counts"]["messages"] == 1


async def test_upgrade_drill_on_existing_data_dir(tmp_path: Path) -> None:
    """Populated dir: drill reuses the db (no re-seed) and replay stays empty."""
    data_dir = tmp_path / "data"
    paths = resolve_paths(data_dir=data_dir).ensure()
    engine = await create_engine(paths.db_path)
    try:
        await apply_migrations(engine)
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO messages (id, role, content, created_at) "
                    "VALUES ('m-existing', 'user', '已有数据', :ts)"
                ),
                {"ts": datetime.now(UTC).isoformat()},
            )
    finally:
        await dispose_engine(engine)

    report = await run_upgrade_drill(data_dir)
    assert report["overall"] is True
    assert all(s["ok"] for s in report["steps"])
    assert _step(report, "init_db")["detail"]["initialized"] is False
    assert _step(report, "replay_migrations")["detail"]["applied"] == []
    assert _step(report, "health_probe")["detail"]["healthy"] is True
    assert _step(report, "verify_backup")["detail"]["ok"] is True
    assert verify_backup(paths, report["backup_id"])["ok"] is True
