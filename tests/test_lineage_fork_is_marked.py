"""规格 §1：用户拥有这位实例的谱系——可备份、迁移、只读查看；分叉要明确标记。"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.continuity.lineage import INSTANCE_STATES, LineageRegistry
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def registry(tmp_path: Path):
    engine = await create_engine(tmp_path / "lineage.db")
    await apply_migrations(engine)
    yield LineageRegistry(engine)
    await dispose_engine(engine)


async def test_a_fork_keeps_the_lineage_and_marks_the_split(registry) -> None:
    """分叉不换谱系：换的是分支、实例与写入世代，并留下一条分叉记录。"""

    before = await registry.ensure()
    after = await registry.fork("两个副本各自生活")

    assert after["lineage_id"] == before["lineage_id"]
    assert after["branch_id"] != before["branch_id"]
    assert after["instance_id"] != before["instance_id"]
    assert after["writer_epoch"] == before["writer_epoch"] + 1

    forks = [item for item in after["history"] if item["kind"] == "fork"]
    assert len(forks) == 1
    assert forks[0]["from_branch_id"] == before["branch_id"]
    assert forks[0]["reason"] == "两个副本各自生活"


def test_the_instance_states_include_a_forked_one() -> None:
    """分叉是一个明确的状态，不是「还在跑」的同义词。"""

    assert "forked" in INSTANCE_STATES
    assert "read_only" in INSTANCE_STATES
    assert "retired" in INSTANCE_STATES


async def test_a_fork_without_a_lineage_is_refused(registry) -> None:
    """没有身份就分叉，等于凭空造一条谱系：拒绝。"""

    with pytest.raises(RuntimeError, match="lineage not initialized"):
        await registry.fork("no identity yet")
