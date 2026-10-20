"""她的半截稿要能被忘掉（P-42）。

P-38 把她的半截稿抄进了私密空间。那份抄本与步骤的 checkpoint **没有链接**，所以
「来源被忘掉」这条规则对它无效——用户忘掉一件事，她抽屉里那份由它而来的稿子还在。

这一片补上链接（迁移 0051：inner_thoughts.source_step_id）并且**读面遮蔽**：来源没了，
那句稿子就读不出来（与 checkpoint 的读面同一条规则：F-4 延伸到部分结果）。

本文件钉住：

- 写进去的草稿**带着它来自哪一步**；
- 那个步骤读不到（找不到了）→ **fail-closed**（也遮蔽）；
- 没有来源链接的普通心事（她自己说的那些）**不受影响**。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.inner.inner_life import InnerLifeStore, add_unfinished_draft_on
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "forget.db")
    applied = await apply_migrations(eng)
    assert "0054_inner_thought_source" in applied
    yield eng
    await dispose_engine(eng)


async def test_a_draft_carries_the_step_it_came_from(engine) -> None:
    async with engine.begin() as conn:
        await add_unfinished_draft_on(
            conn,
            actor="companion",
            content="她写下了一半",
            kind="partial_output",
            source_step_id="step-42",
        )
    items = await InnerLifeStore(engine).list_private()
    assert len(items) == 1
    assert items[0]["source_step_id"] == "step-42", (
        "the link is what lets the read face check the draft's sources later"
    )


async def test_a_draft_whose_step_is_gone_is_redacted(engine) -> None:
    """Fail-closed: a step that cannot be read leaves the draft unreadable.

    We cannot check the sources of a step we cannot see, so the draft is not
    readable either -- readable-because-unknown is how a forgotten fact keeps
    living in her private space.
    """
    async with engine.begin() as conn:
        await add_unfinished_draft_on(
            conn,
            actor="companion",
            content="她写下了一半",
            kind="partial_output",
            source_step_id="step-that-is-not-there",
        )
    items = await InnerLifeStore(engine).list_private()
    assert len(items) == 1
    assert items[0]["content"] == ""
    assert items[0]["redacted"] == "source_invalidated"


async def test_the_shared_half_redacts_too(engine) -> None:
    """What she already let out is not a way around the rule.

    The shared list is the one the user sees most: a draft that left her
    drawer must not become readable there just because it was shared.
    """
    store = InnerLifeStore(engine)
    async with engine.begin() as conn:
        thought_id = await add_unfinished_draft_on(
            conn,
            actor="companion",
            content="她写下了一半",
            kind="partial_output",
            source_step_id="step-that-is-not-there",
        )
    await store.decide_share(thought_id, share=True)
    shared = await store.list_shared()
    assert len(shared) == 1
    assert shared[0]["content"] == ""
    assert shared[0]["redacted"] == "source_invalidated"


async def test_a_plain_thought_is_not_redacted(engine) -> None:
    """Her own words have no step behind them, so nothing to check."""
    store = InnerLifeStore(engine)
    async with engine.begin():
        await store.add_thought(content="我先记一下这周的事")
    items = await store.list_private()
    assert items[0]["content"] == "我先记一下这周的事"
    assert "redacted" not in items[0]
