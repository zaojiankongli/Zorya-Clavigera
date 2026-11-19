from __future__ import annotations

from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.cognition.world_learning import WorldLearningStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    applied = await apply_migrations(eng)
    assert "0016_world_learning" in applied
    yield eng
    await dispose_engine(eng)


async def test_interests_and_extract(engine) -> None:
    w = WorldLearningStore(engine)
    topic = WorldLearningStore.extract_interest("我对天文很感兴趣")
    assert topic == "天文"
    await w.add_interest(topic or "天文")
    items = await w.list_interests()
    assert any(i["topic"] == "天文" for i in items)


async def test_claims_expire(engine) -> None:
    w = WorldLearningStore(engine)
    await w.add_claim(
        claim="限时活动截止到今天",
        source_kind="external",
        valid_until="2020-01-01T00:00:00+00:00",
    )
    expired = await w.expire_old_claims()
    assert expired
    active = await w.active_claims()
    assert all(c["claim"] != "限时活动截止到今天" for c in active)


async def test_viewpoint_low_confidence(engine) -> None:
    w = WorldLearningStore(engine)
    v = await w.add_viewpoint(topic="电影", position="更爱老片")
    assert v["topic"] == "电影"

def test_extract_world_claims_only_public_statements() -> None:
    from sora.cognition.world_learning import extract_world_claims

    assert extract_world_claims("早见空里：哈基米是猫叫的梗") == ["哈基米是猫叫的梗"]
    assert extract_world_claims("曼波指的是曼波鱼") == ["曼波指的是曼波鱼"]
    assert extract_world_claims("我喜欢咖啡") == []
    assert extract_world_claims("你知道哈基米吗") == []


def test_correction_extractor() -> None:
    from sora.cognition.world_learning import extract_correction_targets

    assert extract_correction_targets("不对，曼波是翻车鱼") == ["曼波是翻车鱼"]
    assert extract_correction_targets("普通聊天") == []


async def test_retracting_a_claim_removes_it_from_active(engine) -> None:
    w = WorldLearningStore(engine)
    await w.add_claim(claim="曼波是曼波鱼", source_kind="user")
    removed = await w.retract_claims_matching("曼波是曼波鱼")
    assert len(removed) == 1
    assert await w.active_claims() == []


async def test_stale_candidates_expire(engine) -> None:
    w = WorldLearningStore(engine)
    await w.add_candidate(
        claim="旧的候选",
        evidence="旧的候选",
        source_kind="chat_teaching",
        visibility="private",
    )
    assert await w.pending_candidate_count() == 1
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE knowledge_candidates "
                "SET created_at = '2020-01-01T00:00:00+00:00'"
            )
        )
    assert await w.expire_stale_candidates(days=30) == 1
    assert await w.pending_candidate_count() == 0
    assert await w.active_claims() == []


async def test_corroborated_candidates_are_approved(engine) -> None:
    w = WorldLearningStore(engine)
    for speaker in ("大橘猫", "早见空里"):
        await w.add_candidate(
            claim="曼波是曼波鱼",
            evidence="曼波是曼波鱼",
            source_kind="chat_teaching",
            speaker_name=speaker,
            visibility="group",
        )
    assert await w.active_claims() == []
    approved = await w.promote_corroborated_candidates()
    assert len(approved) == 1
    assert [claim["claim"] for claim in await w.active_claims()] == ["曼波是曼波鱼"]
    assert await w.pending_candidate_count() == 0


async def test_a_single_source_candidate_waits(engine) -> None:
    w = WorldLearningStore(engine)
    await w.add_candidate(
        claim="曼波是曼波鱼",
        evidence="曼波是曼波鱼",
        source_kind="chat_teaching",
        speaker_name="大橘猫",
        visibility="group",
    )
    assert await w.promote_corroborated_candidates() == []
    assert await w.pending_candidate_count() == 1


async def test_the_same_candidate_is_not_stored_twice(engine) -> None:
    w = WorldLearningStore(engine)
    first = await w.add_candidate(
        claim="曼波是曼波鱼",
        evidence="曼波是曼波鱼",
        source_kind="chat_teaching",
        speaker_name="大橘猫",
        visibility="group",
    )
    second = await w.add_candidate(
        claim="曼波是曼波鱼",
        evidence="曼波是曼波鱼",
        source_kind="chat_teaching",
        speaker_name="大橘猫",
        visibility="group",
    )
    assert first["candidate_id"] == second["candidate_id"]
    assert await w.pending_candidate_count() == 1


async def test_conflicting_candidate_is_flagged(engine) -> None:
    w = WorldLearningStore(engine)
    await w.add_claim(claim="曼波是曼波鱼", source_kind="user")
    await w.add_candidate(
        claim="曼波是翻车鱼",
        evidence="曼波是翻车鱼",
        source_kind="chat_teaching",
        visibility="private",
    )
    pending = await w.list_candidates(status="candidate")
    assert pending[0]["reason"] == "conflict"
    assert [claim["claim"] for claim in await w.active_claims()] == ["曼波是曼波鱼"]
