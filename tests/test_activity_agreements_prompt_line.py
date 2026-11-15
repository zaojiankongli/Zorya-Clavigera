"""规格 §7：分歧之后形成的新约定要真的进入下一次对话的上下文。"""

from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.application.activity import ActivityStore
from sora.runtime.contributors import activity_agreements
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def activity(tmp_path: Path):
    engine = await create_engine(tmp_path / "agreements-prompt.db")
    await apply_migrations(engine)
    yield ActivityStore(engine)
    await dispose_engine(engine)


async def test_no_agreement_means_no_line(activity: ActivityStore) -> None:
    assert await activity_agreements(activity, "") is None


async def test_an_active_agreement_reaches_the_prompt(activity: ActivityStore) -> None:
    await activity.propose_agreement(text_content="晚上十点后不打扰")
    line = await activity_agreements(activity, "")
    assert line is not None
    assert line.startswith("相处约定（应遵守）：")
    assert "晚上十点后不打扰" in line


async def test_a_superseded_agreement_leaves_the_prompt(activity: ActivityStore) -> None:
    first = await activity.propose_agreement(text_content="晚上十点后不打扰")
    await activity.supersede_agreement(first["agreement_id"], new_text="晚上十一点后不打扰")
    line = await activity_agreements(activity, "")
    assert line is not None
    assert "晚上十一点后不打扰" in line
    assert "晚上十点后不打扰" not in line


async def test_a_missing_activity_layer_is_not_an_error() -> None:
    assert await activity_agreements(None, "") is None
