from __future__ import annotations

import pytest
import pytest_asyncio

from sora.cognition.world_learning import WorldLearningStore
from sora.ipc.server import CoreContext, handle_command
from sora.memory.contract import MemoryCandidate, MemoryEvent
from sora.memory.providers.native.provider import NativeMemoryProvider
from sora.protocol import Envelope
from sora.protocol.messages import CommandType
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def provider(tmp_path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    memory = NativeMemoryProvider(engine)
    await memory.open()
    yield memory
    await memory.close()


async def _health() -> bool:
    return True


@pytest.mark.asyncio
async def test_memory_provider_status_reports_stats(provider) -> None:
    evidence_id = await provider.observe(
        MemoryEvent(kind="turn", source="test", payload={"text": "用户喜欢咖啡"})
    )
    await provider.remember(
        MemoryCandidate(
            type="fact",
            scope="private",
            privacy="private",
            claim={
                "subject": "用户",
                "predicate": "喜欢",
                "object": "咖啡",
                "value": "咖啡",
            },
            narrative="用户喜欢咖啡",
            source=evidence_id,
        )
    )
    ctx = CoreContext(
        token="test",
        data_dir="test",
        health_fn=_health,
        memory=provider,
    )
    reply = await handle_command(
        ctx,
        Envelope(type=CommandType.MEMORY_PROVIDER_STATUS, payload={}),
    )
    assert str(reply.type.value) == "memory.state"
    assert reply.payload["provider"] == "NativeMemoryProvider"
    assert reply.payload["healthy"] is True
    assert reply.payload["items"] >= 1

@pytest.mark.asyncio
async def test_memory_import_records(provider) -> None:
    ctx = CoreContext(
        token="test",
        data_dir="test",
        health_fn=_health,
        memory=provider,
    )
    records = [
        {
            "type": "fact",
            "scope": "private",
            "privacy": "private",
            "claim": {
                "subject": "用户",
                "predicate": "喜欢",
                "object": "茶",
                "value": "茶",
            },
            "narrative": "用户喜欢茶",
            "source": "",
            "confidence": 0.9,
        }
    ]
    reply = await handle_command(
        ctx,
        Envelope(
            type=CommandType.MEMORY_IMPORT,
            payload={"records": records},
        ),
    )
    assert reply.payload["imported"] == 1
    stats = await provider.stats()
    assert stats.items == 1

@pytest.mark.asyncio
async def test_memory_search_uses_independent_provider(tmp_path) -> None:
    from sora.memory.providers.independent.provider import IndependentMemoryProvider

    provider = IndependentMemoryProvider(tmp_path / "memory.db")
    await provider.open()
    try:
        await provider.remember(
            MemoryCandidate(
                type="fact",
                scope="private",
                privacy="private",
                claim={
                    "subject": "用户",
                    "predicate": "喜欢",
                    "object": "咖啡",
                    "value": "咖啡",
                },
                narrative="用户喜欢咖啡",
                source="test",
            )
        )
        ctx = CoreContext(
            token="test",
            data_dir="test",
            health_fn=_health,
            memory=provider,
        )
        reply = await handle_command(
            ctx,
            Envelope(
                type=CommandType.MEMORY_SEARCH,
                payload={"query": "咖啡"},
            ),
        )
        assert reply.payload["shown"] >= 1
        assert "咖啡" in reply.payload["hits"][0]["display"]
    finally:
        await provider.close()

@pytest.mark.asyncio
async def test_memory_search_rejects_unknown_scope(provider) -> None:
    ctx = CoreContext(
        token="test",
        data_dir="test",
        health_fn=_health,
        memory=provider,
        cognition=object(),
    )
    reply = await handle_command(
        ctx,
        Envelope(
            type=CommandType.MEMORY_SEARCH,
            payload={"query": "咖啡", "scope": "friends"},
        ),
    )
    assert str(reply.type.value) == "error"
    assert reply.payload["code"] == "invalid_request"

@pytest.mark.asyncio
async def test_memory_search_reads_a_group_scope(tmp_path) -> None:
    from sora.memory.providers.independent.provider import (
        IndependentMemoryProvider,
    )
    from sora.store import dispose_engine

    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    memory = IndependentMemoryProvider(tmp_path / "memory.db")
    await memory.open()
    try:
        await memory.remember(
            MemoryCandidate(
                type="fact",
                scope="group:999",
                privacy="private",
                claim={
                    "subject": "群友甲",
                    "predicate": "喜欢",
                    "object": "普洱",
                    "value": "普洱",
                },
                narrative="群友甲喜欢普洱",
                source="test",
                confidence=0.9,
            )
        )
        ctx = CoreContext(
            token="test",
            data_dir="test",
            health_fn=_health,
            memory=memory,
            cognition=object(),
        )
        reply = await handle_command(
            ctx,
            Envelope(
                type=CommandType.MEMORY_SEARCH,
                payload={"query": "普洱", "scope": "group:999"},
            ),
        )
        assert reply.payload["shown"] == 1
        assert "普洱" in reply.payload["hits"][0]["display"]
    finally:
        await memory.close()
        await dispose_engine(engine)


@pytest_asyncio.fixture
async def world(tmp_path):
    engine = await create_engine(tmp_path / "world.db")
    await apply_migrations(engine)
    yield WorldLearningStore(engine)
    await dispose_engine(engine)


@pytest.mark.asyncio
async def test_memory_candidates_list_and_review(world) -> None:
    candidate = await world.add_candidate(
        claim="曼波是曼波鱼",
        evidence="曼波是曼波鱼",
        source_kind="group",
        source_ref="group:42",
        visibility="public",
    )
    ctx = CoreContext(
        token="test",
        data_dir="test",
        health_fn=_health,
        world=world,
    )
    reply = await handle_command(
        ctx,
        Envelope(type=CommandType.MEMORY_CANDIDATES, payload={"status": "candidate"}),
    )
    assert reply.payload["shown"] == 1
    assert reply.payload["total"] == 1
    assert reply.payload["offset"] == 0
    assert reply.payload["more"] is False
    assert reply.payload["candidates"][0]["claim"] == "曼波是曼波鱼"

    reply = await handle_command(
        ctx,
        Envelope(
            type=CommandType.MEMORY_REVIEW_CANDIDATE,
            payload={"candidate_id": candidate["candidate_id"], "status": "approved"},
        ),
    )
    assert reply.payload["candidate"]["status"] == "approved"
    assert [claim["claim"] for claim in await world.active_claims()] == ["曼波是曼波鱼"]


@pytest.mark.asyncio
async def test_memory_person_returns_facts(tmp_path) -> None:
    from sora.memory.providers.independent.provider import IndependentMemoryProvider

    memory = IndependentMemoryProvider(tmp_path / "memory.db")
    await memory.open()
    evidence_id = await memory.observe(
        MemoryEvent(kind="turn", source="test", payload={"text": "大橘猫喜欢薄荷茶"})
    )
    candidate = MemoryCandidate(
        type="fact",
        scope="group:7",
        privacy="private",
        claim={
            "subject": "大橘猫",
            "predicate": "likes",
            "object": "薄荷茶",
            "value": "薄荷茶",
        },
        narrative="大橘猫喜欢薄荷茶",
        source=evidence_id,
        extra={"speaker": "大橘猫"},
    )
    await memory.remember(candidate)
    people = (await memory.insights(limit=10))["people"]
    person = next(row for row in people if row["name"] == "大橘猫")
    ctx = CoreContext(
        token="test",
        data_dir="test",
        health_fn=_health,
        memory=memory,
    )
    reply = await handle_command(
        ctx,
        Envelope(
            type=CommandType.MEMORY_PERSON,
            payload={"person_id": person["id"]},
        ),
    )
    assert reply.payload["person"]["person"]["name"] == "大橘猫"
    assert reply.payload["person"]["fact_count"] >= 1
    assert any(
        "薄荷茶" in fact["narrative"]
        for fact in reply.payload["person"]["facts"]
    )
    assert reply.payload["person"]["preferences"] == [
        {"predicate": "likes", "objects": ["薄荷茶"]}
    ]


@pytest.mark.asyncio
async def test_expired_candidates_are_listed(world) -> None:
    await world.add_candidate(
        claim="过期候选",
        evidence="过期候选",
        source_kind="chat_teaching",
        visibility="private",
        status="expired",
    )
    ctx = CoreContext(
        token="test",
        data_dir="test",
        health_fn=_health,
        world=world,
    )
    reply = await handle_command(
        ctx,
        Envelope(type=CommandType.MEMORY_CANDIDATES, payload={"status": "expired"}),
    )
    assert reply.payload["shown"] == 1
    assert reply.payload["candidates"][0]["status"] == "expired"
