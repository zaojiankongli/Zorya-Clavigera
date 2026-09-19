from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.config import resolve_paths
from sora.continuity.lineage import LineageRegistry, compare_states
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def registry(tmp_path: Path):
    paths = resolve_paths(data_dir=tmp_path / "data").ensure()
    engine = await create_engine(paths.db_path)
    await apply_migrations(engine)
    yield LineageRegistry(engine), engine
    await dispose_engine(engine)


async def test_ensure_creates_identity_hierarchy(registry) -> None:
    reg, _ = registry
    m = await reg.ensure()
    for key in ("character_id", "lineage_id", "instance_id", "device_id", "branch_id"):
        assert m[key]
    assert m["writer_epoch"] == 1
    again = await reg.ensure()
    assert again["lineage_id"] == m["lineage_id"]
    assert again["instance_id"] == m["instance_id"]


async def test_fork_keeps_lineage_rotates_branch_and_epoch(registry) -> None:
    reg, _ = registry
    before = await reg.ensure()
    after = await reg.fork("user wants two lives")
    assert after["lineage_id"] == before["lineage_id"]
    assert after["branch_id"] != before["branch_id"]
    assert after["instance_id"] != before["instance_id"]
    assert after["writer_epoch"] == before["writer_epoch"] + 1
    forks = [h for h in after["history"] if h["kind"] == "fork"]
    assert len(forks) == 1
    assert forks[0]["from_branch_id"] == before["branch_id"]
    assert forks[0]["reason"] == "user wants two lives"


async def test_fork_requires_initialized_lineage(tmp_path: Path) -> None:
    paths = resolve_paths(data_dir=tmp_path / "data2").ensure()
    engine = await create_engine(paths.db_path)
    try:
        await apply_migrations(engine)
        reg = LineageRegistry(engine)
        with pytest.raises(RuntimeError, match="lineage not initialized"):
            await reg.fork("no identity yet")
    finally:
        await dispose_engine(engine)


def test_compare_states_rules() -> None:
    base = {
        "lineage_id": "L1",
        "branch_id": "B1",
        "writer_epoch": 2,
        "state_digest": "abc",
    }
    assert compare_states(base, dict(base))["relation"] == "identical"
    unrelated = compare_states(base, {**base, "lineage_id": "L2"})
    assert unrelated["relation"] == "unrelated"
    assert unrelated["fork"] is False
    branch = compare_states(base, {**base, "branch_id": "B9", "state_digest": "xyz"})
    assert branch["fork"] is True
    assert "same lineage but different branch ids" in branch["reasons"]
    epoch = compare_states(base, {**base, "writer_epoch": 1})
    assert epoch["fork"] is True
    assert "writer epoch mismatch on same branch" in epoch["reasons"]
    content = compare_states(base, {**base, "state_digest": "fff"})
    assert content["fork"] is True
    assert content["resolution_required"] is True
    assert compare_states({}, {"lineage_id": "L"})["relation"] == "unknown"


async def test_state_digest_changes_with_content(registry) -> None:
    reg, engine = registry
    await reg.ensure()
    d1 = await reg.state_digest()
    from sqlalchemy import text

    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO messages (id, role, content, created_at) "
                "VALUES ('m1', 'user', 'hello', '2026-09-18T00:00:00+00:00')"
            )
        )
    d2 = await reg.state_digest()
    assert d1 != d2


async def test_detect_against_backup_state(tmp_path: Path) -> None:
    """Live copy vs stale copy of the same branch is a potential fork (spec §6)."""
    from sora.continuity.lineage import digest_db_file, read_backup_state
    from sora.store.backup import create_backup

    paths = resolve_paths(data_dir=tmp_path / "data3").ensure()
    engine = await create_engine(paths.db_path)
    try:
        await apply_migrations(engine)
        reg = LineageRegistry(engine)
        await reg.ensure()
        res = create_backup(paths)
        backup_db = Path(res["database_path"])
        candidate = read_backup_state(backup_db)
        check = await reg.detect(candidate)
        assert check["relation"] == "identical"
        # now advance the live state: new message + epoch rotation
        from sqlalchemy import text

        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO messages (id, role, content, created_at) "
                    "VALUES ('m2', 'assistant', 'hi', '2026-09-18T01:00:00+00:00')"
                )
            )
        await reg.mark_restored(res["backup_id"])
        check2 = await reg.detect(read_backup_state(backup_db))
        assert check2["fork"] is True
        assert check2["resolution_required"] is True
        assert digest_db_file(backup_db) == candidate["state_digest"]
    finally:
        await dispose_engine(engine)


async def test_manifest_tolerates_corrupt_history(registry) -> None:
    """A corrupt history JSON must not take lineage identity queries down."""
    reg, engine = registry
    await reg.ensure()
    from sqlalchemy import text

    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE app_meta SET value = '{not json' WHERE key = 'lineage.history'")
        )
    m = await reg.manifest()
    assert m is not None
    assert m["history"] == []
    assert m["lineage_id"]
