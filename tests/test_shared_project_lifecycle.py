from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.activity import ActivityStore
from sora.application.shared_project import (
    DEFAULT_PROJECT_ARTIFACT_REGISTRY,
    ProjectArtifactKind,
)
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "shared-project.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


@pytest.mark.asyncio
async def test_shared_project_keeps_typed_lifecycle_and_evidence(engine) -> None:
    activity = ActivityStore(engine)
    project = await activity.create_story(
        title="跨日故事",
        shared_goal="完成第一章",
        source_evidence_id="evidence:create",
    )
    project_id = project["project_id"]

    proposed = await activity.append_contribution(
        project_id=project_id,
        author="companion",
        content="我先提出两个开头方向",
        status="proposed",
    )
    assert proposed and proposed["contributions"][0]["status"] == "proposed"
    with pytest.raises(ValueError, match="source evidence"):
        await activity.append_contribution(
            project_id=project_id,
            author="companion",
            content="已完成第一章",
            status="completed",
        )

    completed = await activity.append_contribution(
        project_id=project_id,
        author="companion",
        content="已完成第一章",
        status="completed",
        source_evidence_id="evidence:tool-result",
    )
    assert completed
    assert completed["artifacts"][-1]["source_evidence_id"] == "evidence:tool-result"
    assert completed["artifacts"][-1]["actor"] == "companion"

    question_id = await activity.add_question(
        project_id,
        "结尾选择哪条线？",
        source_evidence_id="evidence:question",
    )
    decision = await activity.add_decision(
        project_id,
        question="结尾选择哪条线？",
        selected_option="保留开放式结尾",
        rationale="给下一次共同创作留入口",
        source_evidence_id="evidence:decision",
    )
    next_step = await activity.set_next_step(
        project_id,
        text_content="用户选择第二章视角",
        status="waiting",
        waiting_on="user",
        source_evidence_id="evidence:next-step",
    )
    assert decision["status"] == "accepted"
    assert next_step["status"] == "waiting"
    assert await activity.update_question_status(
        project_id,
        question_id,
        "answered",
        source_evidence_id="evidence:answer",
    )

    paused = await activity.set_status(project_id, "paused")
    assert paused and paused["status"] == "paused"
    resumed = await activity.set_status(project_id, "active")
    assert resumed and resumed["next_step"]["waiting_on"] == "user"
    assert resumed["decisions"][0]["selected_option"] == "保留开放式结尾"
    assert resumed["open_questions"] == []


@pytest.mark.asyncio
async def test_project_history_is_bounded_and_restart_safe(tmp_path: Path) -> None:
    first = await create_engine(tmp_path / "shared-project.db")
    await apply_migrations(first)
    try:
        activity = ActivityStore(first)
        project = await activity.create_story(title="长项目")
        project_id = project["project_id"]
        for index in range(25):
            await activity.append_contribution(
                project_id=project_id,
                author="user",
                content=f"第 {index} 个版本",
            )

        bounded = await activity.get_project(project_id, artifact_limit=3)
        assert bounded
        assert len(bounded["artifacts"]) == 3
        assert bounded["artifacts"][0]["version"] == 23
        assert bounded["artifacts"][-1]["version"] == 25
        assert bounded["artifact_count"] == 25
        assert bounded["has_more_artifacts"] is True
    finally:
        await dispose_engine(first)

    reopened = await create_engine(tmp_path / "shared-project.db")
    try:
        await apply_migrations(reopened)
        restored = await ActivityStore(reopened).get_project(project_id, artifact_limit=2)
        assert restored
        assert restored["current_version"] == 25
        assert restored["artifacts"][-1]["content"].endswith("第 24 个版本")
    finally:
        await dispose_engine(reopened)


@pytest.mark.asyncio
async def test_shared_project_query_shapes_use_indexes(engine) -> None:
    async with engine.connect() as conn:
        statements = (
            (
                "SELECT project_id FROM shared_projects ORDER BY updated_at DESC LIMIT 20",
                "IDX_SHARED_PROJECTS_UPDATED",
            ),
            (
                "SELECT artifact_id FROM project_artifacts "
                "WHERE project_id = 'p' ORDER BY version DESC LIMIT 20",
                "IDX_PROJECT_ARTIFACTS_VERSION",
            ),
            (
                "SELECT id FROM project_contributions "
                "WHERE project_id = 'p' ORDER BY created_at DESC LIMIT 20",
                "IDX_PROJECT_CONTRIBUTIONS_RECENT",
            ),
            (
                "SELECT id FROM project_questions "
                "WHERE project_id = 'p' AND status = 'open' "
                "ORDER BY created_at DESC LIMIT 20",
                "IDX_PROJECT_QUESTIONS_STATUS",
            ),
            (
                "SELECT decision_id FROM project_decisions "
                "WHERE project_id = 'p' ORDER BY created_at DESC LIMIT 20",
                "IDX_PROJECT_DECISIONS_",
            ),
            (
                "SELECT next_step_id FROM project_next_steps "
                "WHERE project_id = 'p' AND status IN ('proposed', 'ready', 'waiting') "
                "ORDER BY updated_at DESC LIMIT 1",
                "IDX_PROJECT_NEXT_STEPS_RECENT",
            ),
        )
        for statement, index_name in statements:
            plan = (await conn.execute(text("EXPLAIN QUERY PLAN " + statement))).all()
            rendered = " | ".join(str(row[-1]) for row in plan).upper()
            assert index_name in rendered, f"{statement}: {rendered}"


def test_project_registry_is_static_and_composable() -> None:
    extended = DEFAULT_PROJECT_ARTIFACT_REGISTRY.register(
        ProjectArtifactKind("research", "共同研究摘录")
    )
    assert not DEFAULT_PROJECT_ARTIFACT_REGISTRY.contains("research")
    assert extended.get("research").label == "共同研究摘录"

@pytest.mark.asyncio
async def test_a_restart_keeps_the_disagreement_and_the_next_step_too(tmp_path: Path) -> None:
    """规格 §7：共同项目停两周并重启，恢复产物、分歧与下一步，不只记得项目标题。"""

    first = await create_engine(tmp_path / "restart-project.db")
    await apply_migrations(first)
    try:
        activity = ActivityStore(first)
        project = await activity.create_story(title="长项目", shared_goal="收尾")
        project_id = project["project_id"]
        await activity.append_contribution(
            project_id=project_id, author="user", content="第一稿"
        )
        await activity.add_disagreement(
            project_id,
            topic="主线方向",
            position="日常更贴合用户的阅读习惯",
            actor="companion",
        )
        await activity.set_next_step(
            project_id,
            text_content="把第一章改完",
            actor="user",
            status="ready",
        )
    finally:
        await dispose_engine(first)

    reopened = await create_engine(tmp_path / "restart-project.db")
    try:
        await apply_migrations(reopened)
        restored = await ActivityStore(reopened).get_project(project_id)
        assert restored
        assert restored["artifacts"][-1]["content"] == "第一稿"
        assert restored["disagreements"][0]["topic"] == "主线方向"
        assert restored["disagreements"][0]["status"] == "open"
        assert restored["next_step"]["text"] == "把第一章改完"
        assert restored["next_step"]["status"] == "ready"
    finally:
        await dispose_engine(reopened)
