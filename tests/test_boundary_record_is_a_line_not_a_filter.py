"""规格 §12 边界记录：只有四种句式算「划界线」，其余表达不算。"""

from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.cognition.relationship import SelfRelationshipStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def rel(tmp_path: Path):
    engine = await create_engine(tmp_path / "boundary.db")
    await apply_migrations(engine)
    store = SelfRelationshipStore(engine)
    await store.ensure_row()
    yield store
    await dispose_engine(engine)


async def test_the_four_boundary_phrasings_are_recorded(rel: SelfRelationshipStore) -> None:
    """四种句式都记进边界，且都不惩罚信任。"""

    for index, line in enumerate(("别叫我阿策", "不要叫我宝贝", "请不要提工作", "以后别提那件事")):
        before = (await rel.relationship())["trust"]
        await rel.ingest_user_signal(line)
        after = await rel.relationship()
        assert abs(after["trust"] - before) < 1e-9, f"{line} 让信任变了"
        items = after["boundaries"].get("items", [])
        assert items, f"{line} 没有记进边界"
        assert len(items) >= index + 1


async def test_a_boundary_record_does_not_remove_facts(rel: SelfRelationshipStore) -> None:
    """边界是提示词里的一条界线，不是把事实从库里排掉。"""

    await rel.ingest_user_signal("请不要提工作")
    state = await rel.relationship()
    assert state["boundaries"].get("items")
    # 关系状态里没有任何「已抑制」标记：抑制不是关系层的概念。
    assert "suppressed" not in state
    assert "suppression" not in state
