from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.inner.inner_life import InnerLifeStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    applied = await apply_migrations(eng)
    assert "0014_inner_life" in applied
    yield eng
    await dispose_engine(eng)


async def test_private_not_exported(engine) -> None:
    il = InnerLifeStore(engine)
    t = await il.add_thought(content="想给她一个惊喜", kind="draft")
    assert t["visibility"] == "private"
    assert await il.public_export(t["thought_id"]) is None


async def test_share_then_export(engine) -> None:
    il = InnerLifeStore(engine)
    t = await il.add_thought(content="今天想聊猫")
    await il.decide_share(t["thought_id"], share=True, reason="willing")
    assert await il.public_export(t["thought_id"]) == "今天想聊猫"


async def test_hide_stays_private(engine) -> None:
    il = InnerLifeStore(engine)
    t = await il.add_thought(content="暂时不说")
    await il.decide_share(t["thought_id"], share=False)
    assert await il.public_export(t["thought_id"]) is None
    items = await il.list_private()
    assert any(x["thought_id"] == t["thought_id"] for x in items)
