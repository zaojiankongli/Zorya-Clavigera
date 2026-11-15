# 存下来的作息或截止时间读不出来时要留警告：界面显示与她的实际行为会不一致。

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.presence.companion_life import CompanionLifeStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "companion-life-reading.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_a_stored_workday_that_does_not_parse_is_logged(engine, caplog) -> None:
    """作息读不出来会退回默认窗口，但日志里要看出库里的原值。"""

    store = CompanionLifeStore(engine)
    await store.ensure_schema()
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE companion_life_state SET workday_start = 'garbage' WHERE id = 1")
        )

    with caplog.at_level(logging.WARNING):
        phase = await store.derive_life_state(datetime(2026, 11, 15, 10, 0, tzinfo=UTC))

    assert phase.phase in {"working", "resting", "off_duty", "overtime"}
    assert "stored workday did not parse" in caplog.text
    assert "garbage" in caplog.text
