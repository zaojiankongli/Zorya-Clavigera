"""她记着、还没弄明白的问题，能在聊天里说出来（P-121）。

`activity.open_questions` 早就存在（P-51）：它从她自己的阅读笔记里读回
「我还想知道：…」那一行 ✓。可它**只上过生活卡** ✗——聊天提示词里没有它 ✗，
所以当人在聊天里问「你上次想知道什么」时，她**答不出来** ✓：
她写下的那句话**不在她会话的那个地方** ✓。

这一片只做一件事：**把这些问题放进聊天提示词** ✓——可丢、在用户事实之下、
没有问题时**完全安静** ✓（不是空标题 ✓）。并且明确要求**不要编答案** ✓。

本文件钉住：

- 没有活动源 / 没有问题时 **None**（安静）；
- 有问题时包含问题原文、最多两条、**带"不要编答案"**；
- 规格：**droppable**、**priority < 70（用户事实之下）**、注册在正确位置；
- 提示词真的会渲染它（用真实 registry + 贡献者）。
"""

from __future__ import annotations

from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.activity import ActivityStore
from sora.runtime.contributors import inner_questions
from sora.runtime.prompt import DEFAULT_PROMPT_ASSEMBLY_REGISTRY
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "questions-prompt.db")
    await apply_migrations(engine)
    activity = ActivityStore(engine)
    yield engine, activity
    await dispose_engine(engine)


async def _project_with_question(engine, activity: ActivityStore, question: str) -> None:
    project = await activity.create_story(title="读的材料", owner="shared")
    # Write first (a companion write on a COMPANION-owned project needs the
    # consent gate; the test only needs the owner label open_questions filters
    # on), then mark it as hers.
    await activity.append_contribution(
        project_id=str(project["project_id"]),
        author="companion",
        content=f"读完了大半。\n我还想知道：{question}\n",
    )
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE shared_projects SET owner = 'companion' WHERE project_id = :id"),
            {"id": project["project_id"]},
        )


async def test_no_activity_store_is_quiet() -> None:
    assert await inner_questions(None, "嗯") is None


async def test_no_question_is_quiet(rig) -> None:
    _engine, activity = rig
    assert await inner_questions(activity, "嗯") is None


async def test_the_question_reaches_the_prompt_without_invented_answers(rig) -> None:
    engine, activity = rig
    await _project_with_question(engine, activity, "为什么晚霞是红的")
    line = await inner_questions(activity, "你上次想知道什么")
    assert line is not None
    assert "为什么晚霞是红的" in line
    assert "不要编答案" in line


async def test_at_most_two_questions_are_carried(rig) -> None:
    engine, activity = rig
    for index, question in enumerate(("问题一", "问题二", "问题三")):
        await _project_with_question(engine, activity, f"{question}{index}")
    line = await inner_questions(activity, "嗯")
    assert line is not None
    assert line.count("「") == 2


def test_the_spec_is_droppable_and_below_user_facts() -> None:
    spec = next(
        item
        for item in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs
        if item.id == "inner.questions"
    )
    assert spec.required is False
    assert spec.priority < 70, "an open question is hers, not a user fact"
    assert spec.stability == "volatile"
    # It sits between her day and the skills index: both are 'her side' lines,
    # and the question is more specific than a routine list.
    ids = [item.id for item in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs]
    assert ids.index("life.today") < ids.index("inner.questions") < ids.index("skills.index")
