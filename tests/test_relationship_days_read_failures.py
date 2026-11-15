# 首条消息的时间戳读不出来时，相处天数会算成 0——界面上像刚认识，日志里要看得出原因。

from __future__ import annotations

import logging
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.cognition.relationship import SelfRelationshipStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "relationship-days.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_an_unreadable_first_timestamp_is_logged(engine, caplog) -> None:
    """读数照旧给 0 天，但日志里要点出是时间戳读不出来。"""

    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO messages (id, conversation_id, role, content, created_at, status) "
                "VALUES ('m1', 'c1', 'user', '你好', 'not-a-timestamp', 'complete')",
            )
        )

    store = SelfRelationshipStore(engine)
    with caplog.at_level(logging.WARNING):
        metrics = await store.activity_metrics()

    assert metrics["days_known"] == 0
    assert metrics["effective_turns"] == 1
    assert "first message timestamp unreadable" in caplog.text
