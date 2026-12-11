"""别人私聊她（person:<id>）的记忆作用域：单独记忆、读不到主人、主人也读不到它。

身份与作用域切片（2026-11-23）。主人的私聊是 ``private``；QQ 上别的人私聊她走
``person:onebot:<QQ号>``。这里验三件事：访问判定、真实回合的写入与注入、群聊与
私聊之外的第三种场景不会被当成主人。
"""

from __future__ import annotations

import asyncio

import pytest
import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.cognition.store import CognitionStore
from sora.memory.contract import MemoryCandidate, MemoryQuery
from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.memory.scope import (
    AccessContext,
    AccessEngine,
    is_owner_scope,
    is_person_scope,
    scope_from_short,
)
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

FRIEND = "person:onebot:12345"
OTHER = "person:onebot:67890"


def test_scope_helpers() -> None:
    assert is_owner_scope("private")
    for scope in ("group:999", FRIEND, "world", "self"):
        assert not is_owner_scope(scope)
    assert is_person_scope(FRIEND)
    assert not is_person_scope("person:")
    assert scope_from_short(FRIEND).audience == (FRIEND,)


def test_the_person_scene_sees_only_its_own_person() -> None:
    engine = AccessEngine()
    ctx = AccessContext(scene="person", participants=(FRIEND,))
    assert engine.decide(scope_from_short(FRIEND), ctx).decision == "allow"
    # 主人的私人记忆、她自己的记录、别的朋友、群：一律拒绝。
    for scope in ("private", "self", OTHER, "group:999"):
        assert engine.decide(scope_from_short(scope), ctx).decision == "deny", scope
    # 公开知识照常可用。
    assert engine.decide(scope_from_short("world"), ctx).decision == "allow"


def test_the_owner_and_groups_cannot_read_a_friend() -> None:
    engine = AccessEngine()
    friend = scope_from_short(FRIEND)
    assert engine.decide(friend, AccessContext(scene="private")).decision == "deny"
    assert (
        engine.decide(
            friend, AccessContext(scene="group", participants=("group:999",))
        ).decision
        == "deny"
    )


class CapturingModel:
    profile_id = "configured-test-model"
    supports_tools = False

    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def stream(self, **kwargs):
        self.calls.append(kwargs)
        yield ModelChunk(text="收到。", done=True)


@pytest_asyncio.fixture
async def setup(tmp_path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)

    async def emit(kind, payload):
        return None

    model = CapturingModel()
    provider = IndependentMemoryProvider(tmp_path / "memory.db")
    await provider.open()
    store = ConversationStore(engine)
    cognition = CognitionStore(engine)
    runs = RunController(
        store,
        model,
        emit,
        cognition=cognition,
        memory=provider,
        memory_write=True,
        memory_inject=True,
    )
    yield store, cognition, provider, model, runs
    for run_id in list(runs._active):
        await runs.cancel(run_id)
    await provider.close()
    await dispose_engine(engine)


async def _finish(runs, started) -> None:
    active = runs._active.get(started.get("run_id"))
    if active:
        await asyncio.wait_for(active.task, timeout=10)


def _owner_fact(narrative: str) -> MemoryCandidate:
    return MemoryCandidate(
        type="fact",
        scope="private",
        privacy="private",
        claim={"subject": "用户", "predicate": "claim", "object": narrative, "value": narrative},
        narrative=narrative,
        source="test",
        confidence=0.9,
    )


@pytest.mark.asyncio
async def test_a_friend_turn_writes_its_own_scope_not_the_owner(setup) -> None:
    store, cognition, provider, model, runs = setup
    cid = await store.create_conversation()
    started = await runs.send(
        conversation_id=cid,
        text="我叫小明，我喜欢奶茶。",
        memory_scope=FRIEND,
        speaker_id="onebot:12345",
        speaker_name="小明",
    )
    await _finish(runs, started)

    stats = await provider.stats()
    assert stats.by_scope.get(FRIEND, 0) >= 1
    assert stats.by_scope.get("private", 0) == 0
    # 主人的断言表一行不加：以前这句会被记成「主人叫小明」。
    assert await cognition.list_active_assertions() == []
    hits = (
        await provider.recall(
            MemoryQuery(
                text="奶茶",
                scope=FRIEND,
                access=AccessContext(scene="person", participants=(FRIEND,)),
            )
        )
    ).hits
    assert hits
    assert hits[0].item["subject"] == "onebot:12345"
    assert "小明" in hits[0].item["narrative"]


@pytest.mark.asyncio
async def test_a_friend_turn_never_sees_the_owner_memory(setup) -> None:
    store, cognition, provider, model, runs = setup
    assert await provider.remember(_owner_fact("用户喜欢咖啡豆")) is not None
    cid = await store.create_conversation()
    started = await runs.send(
        conversation_id=cid,
        text="咖啡豆",
        memory_scope=FRIEND,
        speaker_id="onebot:12345",
        speaker_name="小明",
    )
    await _finish(runs, started)
    system = str(model.calls[-1]["system"])
    assert "用户喜欢咖啡豆" not in system
    assert "私聊补充" in system


@pytest.mark.asyncio
async def test_two_friends_do_not_share_memory(setup) -> None:
    store, cognition, provider, model, runs = setup
    first = await store.create_conversation()
    started = await runs.send(
        conversation_id=first,
        text="我喜欢抹茶拿铁。",
        memory_scope=FRIEND,
        speaker_id="onebot:12345",
        speaker_name="小明",
    )
    await _finish(runs, started)
    second = await store.create_conversation()
    started = await runs.send(
        conversation_id=second,
        text="抹茶拿铁",
        memory_scope=OTHER,
        speaker_id="onebot:67890",
        speaker_name="小红",
    )
    await _finish(runs, started)
    assert "抹茶拿铁（" not in str(model.calls[-1]["system"])
