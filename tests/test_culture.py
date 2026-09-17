from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.inner.culture import SharedCultureStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    applied = await apply_migrations(eng)
    assert "0015_shared_culture" in applied
    yield eng
    await dispose_engine(eng)


async def test_meme_lifecycle(engine) -> None:
    c = SharedCultureStore(engine)
    m = await c.remember_meme(text_content="猫猫点头")
    items = await c.list_memes()
    assert any(i["item_id"] == m["item_id"] for i in items)
    assert await c.retire(m["item_id"]) is True
    assert not any(i["item_id"] == m["item_id"] for i in await c.list_memes())
    assert any(i["item_id"] == m["item_id"] for i in await c.list_memes(include_retired=True))


async def test_play_branches(engine) -> None:
    c = SharedCultureStore(engine)
    s = await c.start_play(game_kind="story_branch")
    await c.add_branch(session_id=s["session_id"], branch_label="A", content="她去了海边")
    await c.add_branch(session_id=s["session_id"], branch_label="B", content="她留在家里")
    closed = await c.end_play(s["session_id"], note="选了B")
    assert closed and closed["state"] == "closed"
    listed = await c.list_play()
    assert listed and len(listed[0]["branches"]) == 2


def test_meme_cue() -> None:
    assert SharedCultureStore.meme_cue("记住这个梗：猫猫点头")
    assert SharedCultureStore.meme_cue("今天天气不错") is None
