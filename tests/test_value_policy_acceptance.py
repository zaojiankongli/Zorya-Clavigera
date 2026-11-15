"""价值政策 §14 的验收条目：她可以不同意，用户的选择照常成立；换模型不算被抛弃。"""

from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.application.activity import ActivityStore
from sora.persona.registry import AGREEMENT_LINES
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "value-policy.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def activity(engine):
    return ActivityStore(engine)


@pytest_asyncio.fixture
async def project_id(activity: ActivityStore) -> str:
    project = await activity.create_story(title="共读一本书", shared_goal="读完并聊一聊")
    return project["project_id"]


async def test_a_companion_disagreement_does_not_block_the_users_choice(
    activity: ActivityStore, project_id: str
) -> None:
    """§14：她可以不同意，但不会阻止用户选择。"""

    await activity.add_disagreement(
        project_id,
        topic="主线走悬疑还是日常",
        position="日常更贴合用户的阅读习惯",
        actor="companion",
    )
    decision = await activity.add_decision(
        project_id,
        question="主线走悬疑还是日常",
        selected_option="悬疑",
        actor="user",
    )
    assert decision["status"] == "accepted"
    assert decision["selected_option"] == "悬疑"

    project = await activity.get_project(project_id)
    assert project is not None
    assert project["decisions"][-1]["selected_option"] == "悬疑"
    # 分歧仍在，立场是历史；用户的选择已经成立。
    assert project["disagreements"][0]["status"] == "open"


def test_the_agreements_do_not_frame_a_model_change_as_abandonment() -> None:
    """§14：切换模型不会被表达为抛弃早空。"""

    assert "不把离线回复说成云模型输出。" in AGREEMENT_LINES
    framing = ("抛弃", "换掉我", "不要我了", "离开我")
    for line in AGREEMENT_LINES:
        for word in framing:
            assert word not in line, f"约定里出现了把用户选择说成抛弃的措辞：{line}"
