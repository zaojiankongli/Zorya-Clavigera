from __future__ import annotations

import asyncio

import pytest
import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.cognition.store import CognitionStore
from sora.cognition.world_learning import WorldLearningStore
from sora.memory.contract import MemoryQuery
from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


class CapturingModel:
    profile_id = "configured-test-model"
    supports_tools = False

    def __init__(self) -> None:
        self.calls = []

    async def stream(self, **kwargs):
        self.calls.append(kwargs)
        yield ModelChunk(text="收到。", done=True)


@pytest_asyncio.fixture
async def setup(tmp_path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    cog = CognitionStore(engine)
    model = CapturingModel()

    async def emit(kind, payload):
        return None

    provider = IndependentMemoryProvider(tmp_path / "memory.db")
    await provider.open()
    runs = RunController(
        store,
        model,
        emit,
        cognition=cog,
        memory=provider,
        memory_write=True,
        memory_inject=True,
    )
    runs._world = WorldLearningStore(engine)
    yield store, provider, runs
    for rid in list(runs._active):
        await runs.cancel(rid)
    await provider.close()
    await dispose_engine(engine)


async def _finish(runs, started) -> None:
    active = runs._active.get(started["run_id"])
    if active:
        await asyncio.wait_for(active.task, timeout=5)


@pytest.mark.asyncio
async def test_user_turn_is_mirrored_to_provider(setup) -> None:
    store, provider, runs = setup
    cid = await store.create_conversation()
    started = await runs.send(conversation_id=cid, text="我叫阿策，我喜欢咖啡。")
    await _finish(runs, started)
    stats = await provider.stats()
    assert stats.items >= 1
    result = await provider.recall(
        MemoryQuery(
            text="咖啡", scope="private"
        )
    )
    assert result.hits

@pytest.mark.asyncio
async def test_group_turn_writes_group_scope(setup) -> None:
    from sora.gateway.config import GROUP_CHATTER_MARKER

    store, provider, runs = setup
    cid = await store.create_conversation()
    started = await runs.send(
        conversation_id=cid,
        text="我喜欢喝茶。",
        turn_origin=GROUP_CHATTER_MARKER,
        memory_scope="group:1",
    )
    await _finish(runs, started)
    stats = await provider.stats()
    assert stats.by_scope.get("group:1") == 1

@pytest.mark.asyncio
async def test_group_turn_injects_group_memory(setup) -> None:
    from sora.gateway.config import GROUP_CHATTER_MARKER

    store, provider, runs = setup
    model = runs._model
    cid = await store.create_conversation()
    first = await runs.send(
        conversation_id=cid,
        text="我喜欢喝茶。",
        turn_origin=GROUP_CHATTER_MARKER,
        memory_scope="group:1",
    )
    await _finish(runs, first)
    second = await runs.send(
        conversation_id=cid,
        text="茶",
        turn_origin=GROUP_CHATTER_MARKER,
        memory_scope="group:1",
    )
    await _finish(runs, second)
    assert any("茶" in call["system"] for call in model.calls)

@pytest.mark.asyncio
async def test_group_turn_writes_emotion_and_relationship(setup) -> None:
    from sora.gateway.config import GROUP_CHATTER_MARKER

    store, provider, runs = setup
    cid = await store.create_conversation()
    started = await runs.send(
        conversation_id=cid,
        text="我今天很难过，答应你明天一起散步。",
        turn_origin=GROUP_CHATTER_MARKER,
        memory_scope="group:1",
    )
    await _finish(runs, started)
    stats = await provider.stats()
    assert stats.by_type.get("emotion") == 1
    assert stats.by_type.get("relationship") == 1

@pytest.mark.asyncio
async def test_suppressed_memory_is_not_injected(setup) -> None:
    from sora.gateway.config import GROUP_CHATTER_MARKER

    store, provider, runs = setup
    model = runs._model
    cid = await store.create_conversation()
    first = await runs.send(
        conversation_id=cid,
        text="我喜欢普洱茶。",
        turn_origin=GROUP_CHATTER_MARKER,
        memory_scope="group:1",
    )
    await _finish(runs, first)
    suppress = await runs.send(
        conversation_id=cid,
        text="不要再提普洱茶。",
        turn_origin=GROUP_CHATTER_MARKER,
        memory_scope="group:1",
    )
    await _finish(runs, suppress)
    query = await runs.send(
        conversation_id=cid,
        text="普洱",
        turn_origin=GROUP_CHATTER_MARKER,
        memory_scope="group:1",
    )
    await _finish(runs, query)
    assert "普洱茶" not in model.calls[-1]["system"]
    stats = await provider.stats()
    assert stats.items == 1

@pytest.mark.asyncio
async def test_group_turns_skip_the_bare_text_window(tmp_path) -> None:
    from sora.application.conversation import ConversationStore
    from sora.cognition.store import CognitionStore
    from sora.memory.providers.independent.provider import (
        IndependentMemoryProvider,
    )
    from sora.ports.model import ModelChunk
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    class Model:
        profile_id = "configured-test-model"
        supports_tools = False

        async def stream(self, **kwargs):
            yield ModelChunk(text="收到。", done=True)

    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    provider = IndependentMemoryProvider(tmp_path / "memory.db")
    await provider.open()

    async def emit(kind, payload):
        return None

    runs = RunController(
        ConversationStore(engine),
        Model(),
        emit,
        cognition=CognitionStore(engine),
        memory=provider,
        memory_write=True,
        text_window_s=5.0,
    )
    try:
        started = await runs.send(
            conversation_id=None,
            text="在吗",
            memory_scope="group:999",
        )
        assert started.get("deferred") is not True
    finally:
        for run_id in list(runs._active):
            await runs.cancel(run_id)
        await provider.close()
        await dispose_engine(engine)


@pytest.mark.asyncio
async def test_group_turn_records_speaker_as_person(setup) -> None:
    store, provider, runs = setup
    cid = await store.create_conversation()
    started = await runs.send(
        conversation_id=cid,
        text="大橘猫：我喜欢薄荷茶。",
        memory_scope="group:1",
    )
    await _finish(runs, started)
    people = (await provider.insights(limit=10))["people"]
    names = {row["name"] for row in people}
    assert "大橘猫" in names
    assert all(row["scope"] == "group:1" for row in people if row["name"] == "大橘猫")


@pytest.mark.asyncio
async def test_the_same_speaker_does_not_duplicate(setup) -> None:
    store, provider, runs = setup
    cid = await store.create_conversation()
    for text_in in ("大橘猫：我喜欢薄荷茶。", "大橘猫：我也喜欢乌龙。"):
        started = await runs.send(
            conversation_id=cid, text=text_in, memory_scope="group:1"
        )
        await _finish(runs, started)
    people = (await provider.insights(limit=10))["people"]
    assert len([row for row in people if row["name"] == "大橘猫"]) == 1


@pytest.mark.asyncio
async def test_group_fact_subject_is_the_speaker(setup) -> None:
    from sora.memory.contract import MemoryQuery

    store, provider, runs = setup
    cid = await store.create_conversation()
    started = await runs.send(
        conversation_id=cid,
        text="大橘猫：我喜欢薄荷茶。",
        memory_scope="group:1",
    )
    await _finish(runs, started)
    result = await provider.recall(
        MemoryQuery(text="薄荷茶", scope="group:1", budget=4)
    )
    assert result.hits
    assert result.hits[0].item["narrative"] == "大橘猫喜欢薄荷茶"


@pytest.mark.asyncio
async def test_a_correction_retracts_the_world_claim(setup) -> None:
    store, provider, runs = setup
    await runs._world.add_claim(claim="曼波是曼波鱼", source_kind="user")
    cid = await store.create_conversation()
    started = await runs.send(
        conversation_id=cid, text="不对，曼波是翻车鱼。", memory_scope="private"
    )
    await _finish(runs, started)
    assert await runs._world.active_claims() == []


@pytest.mark.asyncio
async def test_group_turns_share_one_daily_event(setup) -> None:
    store, provider, runs = setup
    cid = await store.create_conversation()
    for line in ("大橘猫：我喜欢薄荷茶。", "大橘猫：我也喜欢乌龙。"):
        started = await runs.send(
            conversation_id=cid, text=line, memory_scope="group:1"
        )
        await _finish(runs, started)
    people = (await provider.insights(limit=10))["people"]
    person = next(row for row in people if row["name"] == "大橘猫")
    profile = await provider.person_profile(person["id"])
    assert profile is not None
    assert len(profile["shared_events"]) == 1
    assert "大橘猫" in profile["shared_events"][0]["participants_json"]


@pytest.mark.asyncio
async def test_shared_event_themes_count_days(setup) -> None:
    store, provider, runs = setup
    cid = await store.create_conversation()
    for line in ("大橘猫：我喜欢薄荷茶。", "大橘猫：再来一杯薄荷茶。"):
        started = await runs.send(
            conversation_id=cid, text=line, memory_scope="group:1"
        )
        await _finish(runs, started)
    people = (await provider.insights(limit=10))["people"]
    person = next(row for row in people if row["name"] == "大橘猫")
    profile = await provider.person_profile(person["id"])
    assert profile is not None
    themes = profile["shared_themes"]
    assert len(themes) == 1
    assert themes[0]["title"] == "群里和大橘猫聊天"
    assert themes[0]["times"] == 1


@pytest.mark.asyncio
async def test_suppression_retracts_world_claims(setup) -> None:
    store, provider, runs = setup
    await runs._world.add_claim(claim="薄荷茶很提神", source_kind="user")
    cid = await store.create_conversation()
    started = await runs.send(
        conversation_id=cid, text="不要再提薄荷茶。", memory_scope="private"
    )
    await _finish(runs, started)
    assert await runs._world.active_claims() == []
