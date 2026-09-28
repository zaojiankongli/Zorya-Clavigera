from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.cognition.store import (
    PREPROCESS_VERSION,
    CognitionStore,
    extract_user_assertions,
    preprocess_chinese,
)
from sora.ports.model import OfflineModel
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    applied = await apply_migrations(eng)
    assert "0005_cognition" in applied
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def cog(engine):
    return CognitionStore(engine)


@pytest_asyncio.fixture
async def store(engine):
    cs = ConversationStore(engine)
    return cs


def test_preprocess_chinese() -> None:
    out = preprocess_chinese("我喜欢猫")
    assert "喜" in out and " " in out
    assert preprocess_chinese("我喜欢猫", version=PREPROCESS_VERSION) == out
    with pytest.raises(ValueError, match="unknown chinese preprocess version"):
        preprocess_chinese("我喜欢猫", version="unknown")


def test_extract_user_assertions() -> None:
    items = extract_user_assertions("你好，我叫阿策，我喜欢猫。")
    preds = {i["predicate"]: i["object"] for i in items}
    assert preds.get("name") == "阿策"
    assert preds.get("likes") == "猫"
    # no invention
    assert extract_user_assertions("今天天气不错") == []


async def test_assertion_supersede_and_fts(cog: CognitionStore) -> None:
    ev = await cog.append_evidence(content="我叫阿策", source="test")
    a1 = await cog.upsert_assertion(
        subject="user", predicate="name", object="阿策", source_evidence_id=ev
    )
    assert a1 is not None
    hits = await cog.search_active("阿策")
    assert any(h.object == "阿策" for h in hits)
    a2 = await cog.upsert_assertion(
        subject="user", predicate="name", object="小策", source_evidence_id=ev
    )
    assert a2 is not None
    active = await cog.list_active_assertions()
    names = [a.object for a in active if a.predicate == "name"]
    assert names == ["小策"]
    hits2 = await cog.search_active("阿策")
    assert all(h.object != "阿策" for h in hits2)


async def test_forget_tombstone_blocks_writeback(cog: CognitionStore) -> None:
    ev = await cog.append_evidence(content="我喜欢狗", source="test")
    a = await cog.upsert_assertion(
        subject="user", predicate="likes", object="狗", source_evidence_id=ev
    )
    assert a is not None
    assert await cog.forget_assertion(a.id) is True
    hits = await cog.search_active("狗")
    assert all(h.object != "狗" for h in hits)
    # late write-back rejected
    again = await cog.upsert_assertion(
        subject="user", predicate="likes", object="狗", source_evidence_id=ev
    )
    assert again is None


async def test_conversation_ingest_memory(store: ConversationStore, cog: CognitionStore, engine):
    events: list[tuple[str, dict]] = []

    async def emit(t: str, p: dict) -> None:
        events.append((t, p))

    runs = RunController(store, OfflineModel(), emit=emit, cognition=cog)
    started = await runs.send(conversation_id=None, text="记住：我叫阿策")
    active = runs._active.get(started["run_id"])
    if active:
        await active.task
    wm = await cog.load_working_memory()
    assert wm is not None
    asserts = await cog.list_active_assertions()
    assert any(a.predicate == "name" for a in asserts)
    assert any(t == "memory.updated" for t, _ in events)
    facts = await cog.user_model_facts()
    assert any(f["predicate"] == "name" for f in facts)


async def test_explicit_importance_is_ingested_and_ranks_memory(
    store: ConversationStore, cog: CognitionStore
) -> None:
    tea_evidence = await cog.append_evidence(content="我喜欢茶。", source="test")
    tea = await cog.upsert_assertion(
        subject="user", predicate="likes", object="茶", source_evidence_id=tea_evidence
    )
    assert tea is not None

    events: list[tuple[str, dict]] = []

    async def emit(topic: str, payload: dict) -> None:
        events.append((topic, payload))

    runs = RunController(store, OfflineModel(), emit=emit, cognition=cog)
    started = await runs.send(conversation_id=None, text="我很喜欢咖啡，这对我的日常很重要。")
    active = runs._active.get(started["run_id"])
    if active:
        await active.task

    selected = await cog.search_active("我喜欢什么", limit=1)
    assert len(selected) == 1
    assert selected[0].object == "咖啡"
    assert selected[0].importance_level == 1
