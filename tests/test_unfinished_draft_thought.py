"""她的半截稿进她的私密空间（P-38）。

规格 §3：她的私密空间放「她对自己活动的草稿」。一次没成的尝试也是她的东西——被拒的
稿子、超时截断的半截，都不是「没有」，而是「还没说完」。

本文件钉住：

- **必须是她写的**：actor=companion 才进；用户自己写的东西不是她的心事（§9 的
  「私密空间成为隐藏用户事实的后门」）；
- **正文是她的原文**，前面只加一句事实说明，不替她多说（person-voice 纪律）；
- **有界**：私密空间放一行，不是一篇；
- **只有这两种 kind 会被这么记**；
- **没写完的稿子不进对话**：规格 §4.2 说截断的半截草稿「不当作成品喂回模型」——它
  仍然可以被读（卡片里），但不会被当作她说出口的一句话发出去。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.inner.inner_life import (
    UNFINISHED_DRAFT_MAX_CHARS,
    InnerLifeStore,
    add_unfinished_draft_on,
)
from sora.ipc.handlers.inner import inner_share
from sora.protocol import CommandType, Envelope

ROOT = Path(__file__).resolve().parents[1]
EXECUTION = ROOT / "core" / "src" / "sora" / "application" / "activity_execution.py"
CARD = ROOT / "shell" / "src" / "components" / "InnerThoughtsCard.vue"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    from sora.store import apply_migrations, create_engine, dispose_engine

    eng = await create_engine(tmp_path / "drafts.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_her_unfinished_draft_becomes_a_private_thought(engine) -> None:
    async with engine.begin() as conn:
        thought_id = await add_unfinished_draft_on(
            conn,
            actor="companion",
            content="阳台上的花换了一半，水还没浇",
            kind="partial_output",
        )
    assert thought_id
    store = InnerLifeStore(engine)
    items = await store.list_private()
    assert len(items) == 1
    assert items[0]["content"] == "我写到一半：阳台上的花换了一半，水还没浇"
    assert items[0]["kind"] == "draft"
    # Private by default: it is hers, and nobody was told.
    assert items[0]["visibility"] == "private"


async def test_the_users_own_draft_never_becomes_her_thought(engine) -> None:
    """The back-door rule (inner-life §9)."""
    async with engine.begin() as conn:
        assert (
            await add_unfinished_draft_on(
                conn, actor="user", content="我自己的半截东西", kind="partial_output"
            )
            == ""
        )
    assert await InnerLifeStore(engine).list_private() == []


async def test_only_the_known_kinds_are_framed(engine) -> None:
    async with engine.begin() as conn:
        assert (
            await add_unfinished_draft_on(
                conn, actor="companion", content="随便什么", kind="note"
            )
            == ""
        )


async def test_a_long_draft_is_bounded_to_one_line(engine) -> None:
    async with engine.begin() as conn:
        await add_unfinished_draft_on(
            conn, actor="companion", content="长" * (UNFINISHED_DRAFT_MAX_CHARS + 50),
            kind="partial_output",
        )
    items = await InnerLifeStore(engine).list_private()
    assert len(items[0]["content"]) <= UNFINISHED_DRAFT_MAX_CHARS + 1
    assert items[0]["content"].endswith("…")


def test_the_failure_path_records_it() -> None:
    """The wiring is what makes the feature real; a unit test alone proves nothing."""
    source = EXECUTION.read_text(encoding="utf-8")
    assert "add_unfinished_draft_on(" in source
    assert "_record_her_unfinished_draft(" in source


async def test_an_unfinished_draft_is_not_published_as_her_words(engine) -> None:
    """It may be read, but it must not be posted as a finished utterance."""
    from sora.application.conversation import ConversationStore

    store = InnerLifeStore(engine)
    async with engine.begin() as conn:
        thought_id = await add_unfinished_draft_on(
            conn, actor="companion", content="只写了一半", kind="partial_output"
        )
    await store.decide_share(thought_id, share=True)

    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    conversation_id = await conversations.create_conversation()

    class _Ctx:
        def __init__(self) -> None:
            self.inner = store
            self.conversations = conversations
            self.events: list[tuple[str, dict]] = []

        async def emit(self, type_: str, payload: dict) -> None:
            self.events.append((type_, payload))

    ctx = _Ctx()
    await inner_share(
        ctx,
        Envelope(
            type=CommandType.INNER_SHARE,
            payload={"thought_id": thought_id, "conversation_id": conversation_id},
        ),
    )
    async with engine.connect() as conn:
        count = (
            await conn.execute(
                text("SELECT COUNT(*) FROM messages WHERE conversation_id = :cid"),
                {"cid": conversation_id},
            )
        ).scalar_one()
    assert count == 0, "a half-written draft must not become her utterance"
    # No SPEECH -- but the private space still broadcasts its two lists (P-39),
    # so the other windows know the state changed.
    kinds = [type_ for type_, _ in ctx.events]
    assert "conversation.message" not in kinds, (
        "an unfinished draft must not be posted as her utterance"
    )


def test_the_card_says_a_draft_is_unfinished() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert "还没写完" in card
    assert "item.kind === 'draft'" in card
