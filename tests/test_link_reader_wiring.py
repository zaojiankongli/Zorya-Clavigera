from __future__ import annotations

import pytest

from sora.app import assemble_runtime, finish_store, preflight_store
from sora.store import dispose_engine
from sora.store.db import set_db_key_resolver


@pytest.mark.asyncio
async def test_the_assembled_runtime_offers_read_link(tmp_path) -> None:
    """装配后的工具面真的有 read_link：能力必须进运行时，不能只存在于测试里。"""

    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    pre = await preflight_store(data_dir=data_dir, cache_dir=tmp_path / "cache")
    paths, engine, applied = await finish_store(pre)
    try:
        runtime = await assemble_runtime(
            pre, paths, engine, applied, "link-probe-token", enable_sqlite_vec=False
        )
        defs = await runtime.ctx.tools.visible_openai_tool_defs()
        names = {d["function"]["name"] for d in defs}
        assert "read_link" in names
        spec = runtime.ctx.tools.registry.get("read_link")
        assert spec is not None
        assert spec.requires_approval is False
    finally:
        await dispose_engine(engine)
        set_db_key_resolver(None)
        if pre.vault_service is not None:
            pre.vault_service.close()
