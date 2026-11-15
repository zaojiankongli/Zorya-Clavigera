"""日记素材读坏时留一条警告：「今天没写」与「读不到写不了」必须分得开。"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest_asyncio

from sora.application.diary import DiaryStore, DiaryWriter
from sora.store import apply_migrations, create_engine, dispose_engine


class _BrokenLifeDay:
    async def today(self, now, limit: int = 8):
        raise RuntimeError("life day store offline")


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "diary-reading.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_a_broken_material_read_is_logged(engine, caplog) -> None:
    """读坏了仍然没有日记（一天读不到不等于那天是空的），但日志里看得到。"""

    writer = DiaryWriter(DiaryStore(engine), None, life_day=_BrokenLifeDay())
    with caplog.at_level(logging.WARNING):
        material = await writer._material(datetime.now(UTC))

    assert material is None
    assert "diary: life day read failed; no diary today" in caplog.text
