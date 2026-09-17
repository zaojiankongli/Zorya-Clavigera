from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.activity import ActivityStore
from sora.application.conversation import ConversationStore
from sora.ports.model import OfflineModel
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    applied = await apply_migrations(eng)
    assert "0007_activity_agreements" in applied
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def activity(engine):
    return ActivityStore(engine)


async def test_story_versions_and_pause(activity: ActivityStore) -> None:
    p = await activity.create_story(title="测试故事")
    assert p["current_version"] == 0
    p2 = await activity.append_contribution(
        project_id=p["project_id"], author="user", content="从前有座山"
    )
    assert p2 and p2["current_version"] == 1
    p3 = await activity.append_contribution(
        project_id=p["project_id"], author="companion", content="山里有座庙"
    )
    assert p3 and p3["current_version"] == 2
    assert "从前有座山" in p3["artifacts"][-1]["content"]
    with pytest.raises(ValueError):
        await activity.set_status(p["project_id"], "nope")
    paused = await activity.set_status(p["project_id"], "paused")
    assert paused and paused["status"] == "paused"
    with pytest.raises(ValueError):
        await activity.append_contribution(
            project_id=p["project_id"], author="user", content="继续"
        )
    resumed = await activity.set_status(p["project_id"], "active")
    assert resumed and resumed["status"] == "active"


async def test_agreements_supersede(activity: ActivityStore) -> None:
    a = await activity.propose_agreement(text_content="晚上十点后不打扰")
    assert a["status"] == "active"
    res = await activity.supersede_agreement(a["agreement_id"], new_text="晚上十一点后不打扰")
    assert res["status"] == "superseded"
    active = await activity.active_agreements()
    texts = [x["text"] for x in active]
    assert "晚上十一点后不打扰" in texts
    assert "晚上十点后不打扰" not in texts


async def test_conversation_story_hook_and_agreement_prompt(engine, activity: ActivityStore):
    store = ConversationStore(engine)
    events: list[tuple[str, dict]] = []

    async def emit(t: str, p: dict) -> None:
        events.append((t, p))

    await activity.propose_agreement(text_content="对话时用轻松语气")
    runs = RunController(store, OfflineModel(), emit=emit, activity=activity)
    started = await runs.send(conversation_id=None, text="我们一起写个故事吧")
    active = runs._active.get(started["run_id"])
    if active:
        await active.task
    projects = await activity.list_projects()
    assert any(p["status"] == "active" and p["current_version"] >= 1 for p in projects)
    assert any(t == "project.updated" for t, _ in events)
