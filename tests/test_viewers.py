# G7：观众识别。只记来过几次与怎么称呼，不记任何一条留言。

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import text

from sora.gateway.viewers import (
    MAX_DISPLAY_NAME_CHARS,
    ViewerRegistry,
    audience_memory_enabled,
    returning_pairs,
)
from sora.store import apply_migrations, create_engine, dispose_engine


def test_audience_memory_is_off_by_default() -> None:
    assert audience_memory_enabled({}) is False
    assert audience_memory_enabled({"SORA_AUDIENCE_MEMORY": ""}) is False
    assert audience_memory_enabled({"SORA_AUDIENCE_MEMORY": "no"}) is False
    assert audience_memory_enabled({"SORA_AUDIENCE_MEMORY": "1"}) is True
    assert audience_memory_enabled({"SORA_AUDIENCE_MEMORY": "ON"}) is True


@pytest.fixture()
async def engine(tmp_path: Path):
    db = await create_engine(tmp_path / "viewers.db")
    await apply_migrations(db)
    yield db
    await dispose_engine(db)


async def _registry(engine, *, enabled: bool) -> ViewerRegistry:
    registry = ViewerRegistry(engine, enabled=enabled)
    await registry.ensure_schema()
    return registry


async def test_a_disabled_registry_writes_nothing(engine) -> None:
    registry = await _registry(engine, enabled=False)
    wrote = await registry.note(
        platform="twitch", sender="alice", display_name="Alice", now="2026-11-12T12:00:00+00:00"
    )
    assert wrote is False
    assert await registry.count(platform="twitch") == 0
    async with engine.connect() as conn:
        rows = (await conn.execute(text("SELECT COUNT(*) FROM audience_identities"))).scalar_one()
    assert rows == 0


async def test_a_first_visit_is_counted(engine) -> None:
    registry = await _registry(engine, enabled=True)
    await registry.note(
        platform="twitch", sender="alice", display_name="Alice", now="2026-11-12T12:00:00+00:00"
    )
    viewer = await registry.known(platform="twitch", sender="alice")
    assert viewer is not None
    assert viewer.display_name == "Alice"
    assert viewer.seen_count == 1
    assert viewer.first_seen_at == viewer.last_seen_at


async def test_a_return_visit_bumps_the_count_and_keeps_the_first_seen(engine) -> None:
    registry = await _registry(engine, enabled=True)
    await registry.note(platform="twitch", sender="alice", display_name="Alice", now="t1")
    await registry.note(platform="twitch", sender="alice", display_name="Alice", now="t2")
    viewer = await registry.known(platform="twitch", sender="alice")
    assert viewer is not None
    assert viewer.seen_count == 2
    assert viewer.first_seen_at == "t1", "第一次出现的时刻不随后来的访问改变"
    assert viewer.last_seen_at == "t2"


async def test_an_empty_display_name_does_not_erase_a_known_one(engine) -> None:
    registry = await _registry(engine, enabled=True)
    await registry.note(platform="twitch", sender="alice", display_name="Alice", now="t1")
    await registry.note(platform="twitch", sender="alice", display_name="", now="t2")
    viewer = await registry.known(platform="twitch", sender="alice")
    assert viewer is not None
    assert viewer.display_name == "Alice"


async def test_the_display_name_is_bounded(engine) -> None:
    registry = await _registry(engine, enabled=True)
    await registry.note(
        platform="twitch", sender="a", display_name="名" * 500, now="t1"
    )
    viewer = await registry.known(platform="twitch", sender="a")
    assert viewer is not None
    assert len(viewer.display_name) == MAX_DISPLAY_NAME_CHARS


async def test_platforms_do_not_share_identities(engine) -> None:
    registry = await _registry(engine, enabled=True)
    await registry.note(platform="twitch", sender="alice", display_name="A", now="t1")
    assert await registry.known(platform="bilibili", sender="alice") is None
    assert await registry.count(platform="twitch") == 1
    assert await registry.count(platform="bilibili") == 0


async def test_recent_viewers_come_back_newest_first(engine) -> None:
    registry = await _registry(engine, enabled=True)
    await registry.note(platform="twitch", sender="old", display_name="O", now="t1")
    await registry.note(platform="twitch", sender="new", display_name="N", now="t2")
    recent = await registry.recent(platform="twitch")
    assert [item.sender for item in recent] == ["new", "old"]


async def test_the_table_holds_no_message_text(engine) -> None:
    """这张表的全部列里没有一个能装下一条留言。"""

    async with engine.connect() as conn:
        rows = (
            await conn.execute(text("PRAGMA table_info(audience_identities)"))
        ).mappings().all()
    columns = {str(row["name"]) for row in rows}
    assert columns == {
        "platform",
        "sender",
        "display_name",
        "first_seen_at",
        "last_seen_at",
        "seen_count",
    }


async def test_status_only_reports_whether_it_is_on(engine) -> None:
    off = ViewerRegistry(engine, enabled=False)
    on = ViewerRegistry(engine, enabled=True)
    assert off.status() == {"enabled": False}
    assert on.status() == {"enabled": True}


async def test_returning_pairs_cover_every_wired_platform(engine) -> None:
    registry = await _registry(engine, enabled=True)
    await registry.note(platform="twitch", sender="alice", now="t1")
    await registry.note(platform="onebot", sender="12345", now="t1")
    await registry.note(platform="qq", sender="owner-openid", now="t1")
    pairs = await returning_pairs(registry)
    assert pairs == {
        ("twitch", "alice"),
        ("onebot", "12345"),
        ("qq", "owner-openid"),
    }


async def test_returning_pairs_are_empty_when_disabled(engine) -> None:
    registry = await _registry(engine, enabled=False)
    assert await returning_pairs(registry) == set()


async def test_a_broken_read_returns_an_empty_set_without_raising(engine) -> None:
    registry = await _registry(engine, enabled=True)
    await registry.note(platform="twitch", sender="alice", now="t1")
    # 真实的损坏状态：表不在了，读必然抛错。缓存应当空手而归，不掀翻调用方。
    async with engine.begin() as conn:
        await conn.execute(text("DROP TABLE audience_identities"))
    assert await returning_pairs(registry) == set()
