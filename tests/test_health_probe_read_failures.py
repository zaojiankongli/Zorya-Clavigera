# 健康探针失败会直接变成 /health 的「不健康」：原因必须留在日志里。

from __future__ import annotations

import logging
from pathlib import Path

import pytest_asyncio

from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.db import health_probe


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "probe.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_a_probe_that_cannot_read_reports_false_and_logs(tmp_path: Path, caplog) -> None:
    """探针读不动时仍返回「不健康」，但日志里要看得出是哪一步失败。"""

    eng = await create_engine(tmp_path / "broken.db")
    await dispose_engine(eng)

    with caplog.at_level(logging.WARNING):
        healthy = await health_probe(eng)

    assert healthy is False
    assert "health probe failed" in caplog.text
