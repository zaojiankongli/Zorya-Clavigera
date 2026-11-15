"""项目问答与内在生活的读失败要留警告：读不到与「没有问题」是两件事。"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest_asyncio

from sora.application.activity import ActivityStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "activity-questions.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_a_failed_project_list_read_is_logged(engine, caplog) -> None:
    """项目清单读不到时没有问题可问，但日志里要看得出是读失败了。"""

    store = ActivityStore(engine)

    async def boom(*args, **kwargs):
        raise RuntimeError("project store offline")

    store.list_projects = boom  # type: ignore[method-assign]
    with caplog.at_level(logging.WARNING):
        questions = await store.open_questions(owner="companion")

    assert questions == []
    assert "activity: project list read failed" in caplog.text
