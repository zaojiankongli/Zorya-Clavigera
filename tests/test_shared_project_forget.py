from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.application.activity import ActivityStore
from sora.application.life import InitiativeStore
from sora.cognition.episode import EpisodeStore
from sora.cognition.lifecycle import forget_assertion
from sora.cognition.store import CognitionStore
from sora.store import apply_migrations, create_engine, dispose_engine

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "project-forget.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


async def test_forget_invalidates_project_episode_agreement_and_initiative(
    engine: AsyncEngine,
) -> None:
    cognition = CognitionStore(engine)
    activity = ActivityStore(engine)
    episode_store = EpisodeStore(engine)
    initiatives = InitiativeStore(engine)

    evidence_id = await cognition.append_evidence(
        content="共同项目的敏感来源",
        source="shared_project_forget_test",
    )
    assertion = await cognition.upsert_assertion(
        subject="user",
        predicate="likes",
        object="共同项目",
        source_evidence_id=evidence_id,
    )
    assert assertion is not None

    project = await activity.create_story(
        title="不应继续显示的项目",
        shared_goal="完成一章",
        source_evidence_id=evidence_id,
    )
    project_id = project["project_id"]
    await activity.append_contribution(
        project_id=project_id,
        author="user",
        content="带来源的产物",
        source_evidence_id=evidence_id,
    )
    await activity.set_next_step(
        project_id,
        text_content="继续下一节",
        waiting_on="user",
        source_evidence_id=evidence_id,
    )
    agreement = await activity.propose_agreement(
        text_content="来源相关的相处约定",
        source_evidence_id=evidence_id,
    )
    candidate = await initiatives.propose(
        kind="project_follow_up",
        reason="继续共同项目",
        payload={"project_id": project_id},
        source_evidence_id=evidence_id,
    )
    episode = await episode_store.create_episode(
        title="共同项目经历",
        evidence_refs=[f"evidence:{evidence_id}"],
        summary="项目摘要",
        activity_id=project_id,
    )

    assert await forget_assertion(engine, assertion.id, "test_forget")

    invalidated = await activity.get_project(project_id)
    assert invalidated is not None
    assert invalidated["status"] == "invalidated"
    assert invalidated["title"] == ""
    assert invalidated["artifacts"] == []
    assert invalidated["next_step"] is None
    assert await activity.active_agreements() == []
    assert await initiatives.list_proposed() == []

    stored_episode = await episode_store.get_episode(episode_id=episode["episode_id"])
    assert stored_episode is not None
    assert stored_episode["status"] == "invalidated"

    async with engine.connect() as conn:
        tombstone_types = {
            row[0]
            for row in (
                await conn.execute(
                    text(
                        "SELECT target_type FROM memory_tombstones "
                        "WHERE target_id IN (:project, :agreement, :candidate)"
                    ),
                    {
                        "project": project_id,
                        "agreement": agreement["agreement_id"],
                        "candidate": candidate["candidate_id"],
                    },
                )
            ).all()
        }
    assert {"shared_project", "relationship_agreement", "initiative"} <= tombstone_types
