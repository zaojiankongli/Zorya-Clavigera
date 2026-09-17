from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.application.life import GoalLifeStore, InitiativeStore, decide_initiative
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    applied = await apply_migrations(eng)
    assert "0011_goals_decision" in applied
    yield eng
    await dispose_engine(eng)


async def test_goal_steps_and_complete(engine) -> None:
    g = GoalLifeStore(engine)
    goal = await g.create_goal(title="整理书架", steps=["分类", "上架", "记录"])
    assert goal["status"] == "active"
    g1 = await g.advance_goal(goal["goal_id"])
    assert g1 and sum(1 for s in g1["steps"] if s["status"] == "done") == 1
    await g.advance_goal(goal["goal_id"])
    g3 = await g.advance_goal(goal["goal_id"])
    assert g3 and g3["status"] == "done"


async def test_initiative_act_and_decide(engine) -> None:
    g = GoalLifeStore(engine)
    init = InitiativeStore(engine)
    await g.create_goal(title="写日记", steps=["写一句"])
    cand = await decide_initiative(
        goals=g, initiatives=init, metacog_action=None, user_just_spoke=False
    )
    assert cand and cand["kind"] == "act"
    items = await init.list_proposed()
    assert any(c["candidate_id"] == cand["candidate_id"] for c in items)
    res = await init.decide(cand["candidate_id"], accept=False)
    assert res["state"] == "rejected"
    assert not any(c["candidate_id"] == cand["candidate_id"] for c in await init.list_proposed())


async def test_initiative_silence_without_goals(engine) -> None:
    g = GoalLifeStore(engine)
    init = InitiativeStore(engine)
    cand = await decide_initiative(
        goals=g, initiatives=init, metacog_action=None, user_just_spoke=False
    )
    assert cand and cand["kind"] == "silence"


async def test_initiative_ask_when_abstain(engine) -> None:
    g = GoalLifeStore(engine)
    init = InitiativeStore(engine)
    cand = await decide_initiative(
        goals=g, initiatives=init, metacog_action="abstain", user_just_spoke=False
    )
    assert cand and cand["kind"] == "ask"


async def test_no_initiative_when_answering_user(engine) -> None:
    g = GoalLifeStore(engine)
    init = InitiativeStore(engine)
    cand = await decide_initiative(
        goals=g, initiatives=init, metacog_action="answer", user_just_spoke=True
    )
    assert cand is None
