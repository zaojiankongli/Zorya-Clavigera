from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
import pytest_asyncio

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

@pytest.mark.asyncio
async def test_a_group_turn_writes_a_world_claim(engine) -> None:
    from sora.application.conversation import ConversationStore
    from sora.cognition.store import CognitionStore
    from sora.memory.providers.independent.provider import (
        IndependentMemoryProvider,
    )
    from sora.ports.model import ModelChunk
    from sora.runtime.runs import RunController

    class Model:
        profile_id = "configured-test-model"
        supports_tools = False

        async def stream(self, **kwargs):
            yield ModelChunk(text="收到。", done=True)

    provider = IndependentMemoryProvider(
        Path(engine.url.database).with_name("memory.db")
    )
    await provider.open()

    async def emit(kind, payload):
        return None

    runs = RunController(
        ConversationStore(engine),
        Model(),
        emit,
        cognition=CognitionStore(engine),
        world=WorldLearningStore(engine),
        memory=provider,
        memory_write=True,
    )
    try:
        started = await runs.send(
            conversation_id=None,
            text="早见空里：哈基米是猫叫的梗",
            memory_scope="group:999",
        )
        active = runs._active.get(started["run_id"])
        assert active is not None
        await asyncio.wait_for(active.task, timeout=10)
        claims = await WorldLearningStore(engine).active_claims()
        assert any("哈基米是猫叫的梗" in claim["claim"] for claim in claims)
    finally:
        for run_id in list(runs._active):
            await runs.cancel(run_id)
        await provider.close()
