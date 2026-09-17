from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.cognition.simulation import SimulationStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    applied = await apply_migrations(eng)
    assert "0013_simulation" in applied
    yield eng
    await dispose_engine(eng)


async def test_plan_simulation_isolated(engine) -> None:
    sim = SimulationStore(engine)
    res = await sim.plan_goal(goal_title="写故事", pending_steps=["开头"])
    assert res["world"] == "simulation"
    assert len(res["branches"]) >= 2
    # no evidence tables written
    from sqlalchemy import text

    async with engine.connect() as conn:
        n = (await conn.execute(text("SELECT COUNT(*) FROM assertions"))).scalar_one()
    assert int(n) == 0


async def test_counterfactual(engine) -> None:
    sim = SimulationStore(engine)
    res = await sim.counterfactual(event_summary="上次我说得太快")
    assert res["kind"] == "counterfactual"
    items = await sim.list_simulations()
    assert any(i["simulation_id"] == res["simulation_id"] for i in items)
