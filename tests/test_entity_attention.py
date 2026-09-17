from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.cognition.store import CognitionStore
from sora.cognition.world import AttentionStore, EntityRegistry, Metacognition, Perception
from sora.ports.model import OfflineModel
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    applied = await apply_migrations(eng)
    assert "0006_entity_attention" in applied
    yield eng
    await dispose_engine(eng)


async def test_entity_resolve_and_merge(engine) -> None:
    reg = EntityRegistry(engine)
    a = await reg.resolve_or_create("阿策")
    b = await reg.resolve_or_create("阿策")
    assert a["entity_id"] == b["entity_id"]
    c = await reg.resolve_or_create("小策")
    assert c["entity_id"] != a["entity_id"]
    await reg.merge(c["entity_id"], a["entity_id"])
    d = await reg.resolve_or_create("小策")
    # alias remapped to merged target
    assert d["entity_id"] == a["entity_id"]


async def test_perception_reliability_and_attention(engine) -> None:
    perc = Perception()
    assert perc.reliability("explicit") > perc.reliability("inference")
    oid = await perc.record(engine, source_kind="explicit", content="用户说喜欢猫")
    assert oid
    att = AttentionStore(engine)
    await att.set_focus(current_entities=["阿策"], retrieved_memories=["user:likes=猫"])
    focus = await att.get_focus()
    assert focus["current_entities"] == ["阿策"]


async def test_metacog_abstain_and_answer(engine) -> None:
    meta = Metacognition(engine)
    low = await meta.assess(query="你喜欢什么颜色", hit_count=0)
    assert low["decided_action"] == "abstain"
    high = await meta.assess(query="我叫什么", hit_count=1, top_confidence=1.0)
    assert high["decided_action"] == "answer"
    mid = await meta.assess(query="我喜欢猫吗", hit_count=2, top_confidence=0.7)
    assert mid["decided_action"] == "clarify"
    claims = await meta.last_claims()
    assert len(claims) >= 3


async def test_conversation_wires_entity_attention_metacog(engine) -> None:
    store = ConversationStore(engine)
    cog = CognitionStore(engine)
    ent = EntityRegistry(engine)
    att = AttentionStore(engine)
    meta = Metacognition(engine)
    events: list[tuple[str, dict]] = []

    async def emit(t: str, p: dict) -> None:
        events.append((t, p))

    runs = RunController(
        store,
        OfflineModel(),
        emit=emit,
        cognition=cog,
        entities=ent,
        attention=att,
        metacog=meta,
    )
    started = await runs.send(conversation_id=None, text="我叫阿策，我喜欢猫")
    active = runs._active.get(started["run_id"])
    if active:
        await active.task
    focus = await att.get_focus()
    assert focus.get("current_entities")
    mem_events = [p for t, p in events if t == "memory.updated"]
    assert mem_events and mem_events[-1].get("metacognition") is not None
