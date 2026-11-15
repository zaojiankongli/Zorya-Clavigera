"""接包失败不能在目标位置留下数据库：留下的库会让「只接受全新安装」把重试挡掉。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest_asyncio

from sora.config import resolve_paths
from sora.continuity.lineage import LineageRegistry, digest_db_file
from sora.continuity.migration import (
    PACKAGE_MANIFEST,
    PACKAGE_STATE_DB,
    _hash_tree,
    accept_migration,
    prepare_migration,
)
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def packaged(tmp_path: Path):
    paths = resolve_paths(data_dir=tmp_path / "src" / "data").ensure()
    engine = await create_engine(paths.db_path)
    await apply_migrations(engine)
    lineage = LineageRegistry(engine)
    await lineage.ensure()
    try:
        prepared = await prepare_migration(paths, lineage)
    finally:
        await dispose_engine(engine)
    yield Path(prepared["package_dir"]), prepared["handoff_token"], tmp_path


def _strip_lineage_and_rehash(package_dir: Path) -> None:
    """把包里那张库的 lineage 身份删掉，再把清单重算成一致的。"""

    db = package_dir / PACKAGE_STATE_DB
    conn = sqlite3.connect(str(db))
    try:
        conn.execute("DELETE FROM app_meta WHERE key LIKE 'lineage.%'")
        conn.commit()
    finally:
        conn.close()
    manifest = json.loads((package_dir / PACKAGE_MANIFEST).read_text(encoding="utf-8"))
    manifest["state_root_hash"] = digest_db_file(db)
    files = _hash_tree(package_dir)
    files.pop(PACKAGE_MANIFEST, None)
    manifest["files"] = files
    (package_dir / PACKAGE_MANIFEST).write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def test_a_package_without_lineage_leaves_the_target_empty(packaged) -> None:
    package_dir, token, tmp_path = packaged
    _strip_lineage_and_rehash(package_dir)

    target = resolve_paths(data_dir=tmp_path / "dst" / "data").ensure()
    out = accept_migration(target, package_dir, token)

    assert out["accepted"] is False
    assert "no lineage identity" in out["error"]
    assert not target.db_path.exists(), "失败在目标位置留下了一个库，重试会被守卫挡掉"
    staged = target.db_path.with_name(target.db_path.name + ".accepting")
    assert not staged.exists(), "暂存文件没有清掉"
