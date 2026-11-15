# 存下来的在场声明与生活日时间戳读不出来时要留警告：前者会替用户改声明，后者会让日界错位。

from __future__ import annotations

import logging
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.presence.life_day import LifeDayStore
from sora.presence.user_presence import UserPresenceStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "presence-reading.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_an_unreadable_presence_declaration_is_logged(engine, caplog) -> None:
    """坏掉的声明退回 available，但日志里要看得到原值。"""

    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO app_meta (key, value) VALUES ('user_presence', 'not json') "
                "ON CONFLICT(key) DO UPDATE SET value = 'not json'",
            )
        )

    store = UserPresenceStore(engine)
    with caplog.at_level(logging.WARNING):
        status = await store.get()

    assert status == "available"
    assert "stored declaration is unreadable" in caplog.text


async def test_a_life_day_row_with_a_bad_timestamp_is_logged(engine, caplog) -> None:
    """时间戳读不出来那种行会被跳过，日志里带事件 id。"""

    store = LifeDayStore(engine)
    await store.ensure_schema()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO life_day_events "
                "(event_id, kind, summary, created_at, day, origin) "
                "VALUES ('e1', 'step_completed', '我把一件事推进了一步', "
                "'not-a-time', '2026-11-15', 'companion')",
            )
        )

    with caplog.at_level(logging.WARNING):
        moved = await store.recompute_days()

    assert moved == 0
    assert "event e1 has an unreadable created_at" in caplog.text
