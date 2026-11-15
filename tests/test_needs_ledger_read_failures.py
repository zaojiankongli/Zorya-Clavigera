# 贡献账本读不出来时趋势会显示成「平稳」：这个错误结论必须留痕。

from __future__ import annotations

import logging
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.presence.needs import NeedsStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "needs-reading.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_an_unreadable_contributor_ledger_is_logged(engine, caplog) -> None:
    """账本坏掉时那次写入会从空账本重来，日志里要看得出这段历史丢了。"""

    store = NeedsStore(engine)
    await store.ensure_schema()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE companion_needs SET contributors = 'not json' "
                "WHERE need_id = 'connection'",
            )
        )

    with caplog.at_level(logging.WARNING):
        await store.apply_event(
            deltas={"connection": 0.05},
            source="test_event",
            now_iso="2026-11-15T10:00:00+00:00",
        )

    assert "contributor ledger for 'connection' is unreadable" in caplog.text
