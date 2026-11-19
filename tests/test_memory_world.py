from __future__ import annotations

import pytest
import pytest_asyncio

from sora.cognition.world_learning import WorldLearningStore
from sora.memory.contract import MemoryQuery
from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.memory.scope import AccessContext
from sora.memory.world_sync import sync_world_claims
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def setup(tmp_path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    provider = IndependentMemoryProvider(tmp_path / "memory.db")
    await provider.open()
    yield engine, provider
    await provider.close()
    await dispose_engine(engine)


@pytest.mark.asyncio
async def test_world_claims_are_mirrored_and_recalled(setup) -> None:
    engine, provider = setup
    world = WorldLearningStore(engine)
    await world.add_claim(claim="茶是温性的", source_kind="user")

    written = await sync_world_claims(provider, await world.active_claims())
    assert written == 1

    result = await provider.recall(
        MemoryQuery(
            text="茶",
            scope="world",
            budget=4,
            access=AccessContext(scene="group"),
        )
    )
    assert any("茶是温性的" in hit.item["narrative"] for hit in result.hits)


@pytest.mark.asyncio
async def test_world_sync_is_idempotent(setup) -> None:
    engine, provider = setup
    world = WorldLearningStore(engine)
    await world.add_claim(claim="茶是温性的", source_kind="user")
    claims = await world.active_claims()

    assert await sync_world_claims(provider, claims) == 1
    assert await sync_world_claims(provider, claims) == 1

    stats = await provider.stats()
    assert stats.by_scope.get("world") == 1

def test_group_scene_reads_public_knowledge_only() -> None:
    from sora.memory.scope import AccessContext, AccessEngine, scope_from_short

    engine = AccessEngine()
    assert (
        engine.decide(scope_from_short("world"), AccessContext(scene="group")).decision
        == "allow"
    )
    assert (
        engine.decide(
            scope_from_short("private"), AccessContext(scene="group")
        ).decision
        == "deny"
    )

def test_private_scene_reads_public_knowledge_only() -> None:
    from sora.memory.scope import AccessContext, AccessEngine, scope_from_short

    engine = AccessEngine()
    assert (
        engine.decide(scope_from_short("world"), AccessContext(scene="private")).decision
        == "allow"
    )
    assert (
        engine.decide(scope_from_short("private"), AccessContext(scene="private")).decision
        == "allow"
    )
    assert (
        engine.decide(
            scope_from_short("group:999"), AccessContext(scene="private")
        ).decision
        == "deny"
    )
