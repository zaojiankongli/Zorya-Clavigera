"""她的抽屉可以被清空：删掉她的一件心事（P-63）。

inner-life §10 的首版要两个入口：**查看**与**删除**。查看早就有（那张卡 ✓），**删除**一直没有
——所以她的抽屉只进不出。

这一片补上删除这一半，规矩是照着「已经说出口的话收不回来」定的：

- **只有私下的那一半能删** ✓：她已经说出口的话在**对话里**，把抽屉里那份抄本删掉并不能让她
  没说那句话——那是「收回」（hide）的事，不是「删掉」的事；
- **字要真的没有** ✓：只把行藏起来、字还留在库里，「我让你忘了吧」就是句客气话；
- **行留下**（墓碑）✓：撤回了什么这件事本身要能回答；
- **只删她自己的东西** ✓：私密空间不能变成藏用户事实的后门（§9）。

本文件钉住：

- 删掉之后，那一行**不在抽屉里了**，而且**字没了**（只剩一行墓碑）；
- 删一个**已经说出口**的（visibility=shared）**不生效** ✓；
- 删一个不存在的 id **不炸**（返回 false ✓）；
- 壳上**有**这个入口，而且是**两步**（先问，再删）✓。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.inner.inner_life import InnerLifeStore
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]
CARD = REPO / "shell" / "src" / "components" / "InnerThoughtsCard.vue"
COMPOSABLE = REPO / "shell" / "src" / "composables" / "useCompanion.ts"


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    eng = await create_engine(tmp_path / "forget.db")
    await apply_migrations(eng)
    yield InnerLifeStore(eng)
    await dispose_engine(eng)


async def test_a_deleted_thought_leaves_the_drawer_and_its_words(store) -> None:
    """A delete that only hides the row would make the promise a fiction."""
    thought = await store.add_thought(content="我先记一下这周的事", kind="thought")
    assert await store.forget_private_item(thought["thought_id"]) is True

    items = await store.list_private()
    assert items == [], "the drawer must not list it any more"

    async with store._engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT content, status FROM inner_thoughts WHERE thought_id = :id"
                ),
                {"id": thought["thought_id"]},
            )
        ).all()
    assert len(rows) == 1, "the row stays as a tombstone"
    assert rows[0][0] == "", "but the words are gone"
    assert rows[0][1] == "forgotten"


async def test_what_she_already_said_cannot_be_deleted(store) -> None:
    """It was said: it is in the conversation, and the drawer is not the conversation."""
    thought = await store.add_thought(content="我先记一下这周的事", kind="thought")
    await store.decide_share(thought["thought_id"], share=True)
    assert await store.forget_private_item(thought["thought_id"]) is False
    shared = await store.list_shared()
    assert [item["thought_id"] for item in shared] == [thought["thought_id"]], (
        "the shared half is not the drawer's to erase"
    )


async def test_forgetting_something_that_is_not_there_is_not_a_crash(store) -> None:
    assert await store.forget_private_item("no-such-thought") is False
    assert await store.forget_private_item("") is False


def test_the_drawer_offers_a_two_step_delete() -> None:
    """One click asks, the second one does it."""
    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="inner-forget"' in card
    assert 'data-testid="inner-forget-confirm"' in card
    assert 'data-testid="inner-forget-cancel"' in card
    composable = COMPOSABLE.read_text(encoding="utf-8")
    assert "inner.forget" in composable
    assert "forgetThought" in composable
