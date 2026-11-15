# 向量检索探针失败时，健康面只剩一句 unavailable：原因必须留在日志里。

from __future__ import annotations

import logging
from pathlib import Path

from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.vector import ensure_vec


async def test_a_failed_vector_probe_is_logged(tmp_path: Path, monkeypatch, caplog) -> None:
    """扩展没能挂到连接上时返回 (False, None)，同时把原因写进日志。"""

    from sora.store import vector as vector_module

    # 这台机器的 venv 里装了 sqlite_vec，正常路径会挂载成功；把挂载步骤换成空操作，
    # 才测得到「探针本身失败」这一支。
    monkeypatch.setattr(vector_module, "_try_load_on_connection", lambda _conn: None)
    engine = await create_engine(tmp_path / "vec.db")
    await apply_migrations(engine)
    try:
        with caplog.at_level(logging.WARNING):
            ok, version = await ensure_vec(engine)
    finally:
        await dispose_engine(engine)

    assert ok is False and version is None
    assert "vector search probe failed" in caplog.text
