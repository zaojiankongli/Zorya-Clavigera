# 节奏画像里读不出来的时间戳要被数出来：它们不进时段直方图，分布会因此偏。

from __future__ import annotations

import logging
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.presence.rhythm import UserRhythm
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "rhythm-reading.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_an_unreadable_timestamp_is_counted(engine, caplog) -> None:
    """坏时间戳仍计入消息数、但不进直方图，日志里说出有几条。"""

    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO messages (id, role, content, created_at) "
                "VALUES ('m1', 'user', '你好', 'not-a-timestamp')",
            )
        )

    store = UserRhythm(engine)
    with caplog.at_level(logging.WARNING):
        profile = await store.profile()

    assert profile.total_messages == 1
    assert "1 message timestamp(s) unreadable" in caplog.text
