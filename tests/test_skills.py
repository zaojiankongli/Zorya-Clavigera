from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.capability.skills import SkillGrowthStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    applied = await apply_migrations(eng)
    assert "0017_skill_growth" in applied
    yield eng
    await dispose_engine(eng)


async def test_register_and_claim_without_trials(engine) -> None:
    s = SkillGrowthStore(engine)
    cap = await s.register_capability(name="open_link", risk="medium", enabled=True)
    assert await s.claim_can_do(cap["capability_id"]) is False


async def test_trials_raise_confidence(engine) -> None:
    s = SkillGrowthStore(engine)
    cap = await s.register_capability(name="save_note", enabled=True)
    for _ in range(4):
        await s.record_trial(capability_id=cap["capability_id"], outcome="success")
    assert await s.claim_can_do(cap["capability_id"]) is True
    await s.set_status(cap["capability_id"], "disabled")
    assert await s.claim_can_do(cap["capability_id"]) is False


async def test_fail_lowers_confidence(engine) -> None:
    s = SkillGrowthStore(engine)
    cap = await s.register_capability(name="notify", enabled=True)
    await s.record_trial(capability_id=cap["capability_id"], outcome="success")
    before = await s.competence(cap["capability_id"])
    await s.record_trial(capability_id=cap["capability_id"], outcome="fail")
    after = await s.competence(cap["capability_id"])
    assert before is not None and after is not None and after < before
