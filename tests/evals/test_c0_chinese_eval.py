"""C0 Chinese fixed evaluation cases (plan acceptance)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest_asyncio

from sora.application.activity import ActivityStore
from sora.application.conversation import ConversationStore
from sora.cognition.indexing import EmbeddingIndexStore
from sora.cognition.store import CognitionStore, extract_user_assertions
from sora.cognition.world import Metacognition
from sora.ports.model import OfflineModel
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def cog(engine):
    return CognitionStore(engine)


async def test_cn01_rewrite_recall_name(cog: CognitionStore) -> None:
    """CN-01: 用户自述称呼可被 FTS 召回。"""
    ev = await cog.append_evidence(content="我叫阿策", source="eval")
    await cog.upsert_assertion(
        subject="user", predicate="name", object="阿策", source_evidence_id=ev
    )
    hits = await cog.search_active("阿策")
    assert any(h.predicate == "name" and h.object == "阿策" for h in hits)


async def test_cn02_supersede_nickname(cog: CognitionStore) -> None:
    """CN-02: 别叫旧名、改新名后旧断言不再 active。"""
    ev = await cog.append_evidence(content="我叫阿策", source="eval")
    await cog.upsert_assertion(
        subject="user", predicate="name", object="阿策", source_evidence_id=ev
    )
    items = extract_user_assertions("别叫我阿策，叫我小策")
    names = [i for i in items if i["predicate"] == "name"]
    assert any(i["object"] == "小策" for i in names)
    for i in names:
        await cog.upsert_assertion(
            subject=i["subject"],
            predicate=i["predicate"],
            object=i["object"],
            source_evidence_id=ev,
        )
    active = [a for a in await cog.list_active_assertions() if a.predicate == "name"]
    assert [a.object for a in active] == ["小策"]
    hits_old = await cog.search_active("阿策")
    assert all(h.object != "阿策" for h in hits_old)


async def test_cn03_forget_likes_cat(cog: CognitionStore) -> None:
    """CN-03: 删除后不召回，且拒绝迟到写回。"""
    ev = await cog.append_evidence(content="我喜欢猫", source="eval")
    a = await cog.upsert_assertion(
        subject="user", predicate="likes", object="猫", source_evidence_id=ev
    )
    assert a is not None
    assert await cog.forget_assertion(a.id) is True
    assert all(h.object != "猫" for h in await cog.search_active("猫"))
    assert (
        await cog.upsert_assertion(
            subject="user", predicate="likes", object="猫", source_evidence_id=ev
        )
        is None
    )


async def test_cn04_abstain_without_evidence(engine, cog: CognitionStore) -> None:
    """CN-04: 无证据时元认知 abstain，不编造颜色偏好。"""
    meta = Metacognition(engine)
    hits = await cog.search_active("你喜欢什么颜色")
    res = await meta.assess(query="你喜欢什么颜色", hit_count=len(hits))
    assert res["decided_action"] == "abstain"


async def test_cn05_no_invent_likes_dog(cog: CognitionStore) -> None:
    """CN-05: 从未自述喜欢狗，规则抽取不得产生该断言。"""
    assert extract_user_assertions("你喜欢狗吗") == []
    ev = await cog.append_evidence(content="今天天气不错", source="eval")
    await cog.upsert_assertion(
        subject="user", predicate="likes", object="猫", source_evidence_id=ev
    )
    hits = await cog.search_active("狗")
    assert all(h.object != "狗" for h in hits)


async def test_cn06_fts_without_vector(engine, cog: CognitionStore) -> None:
    """CN-06: 关向量/outbox 不 drain，FTS 仍可用。"""
    idx = EmbeddingIndexStore(engine, cognition=cog)
    await idx.ensure_space()
    ev = await cog.append_evidence(content="我叫阿策", source="eval")
    await cog.upsert_assertion(
        subject="user", predicate="name", object="阿策", source_evidence_id=ev
    )
    # do not drain outbox / no embedding provider
    stats = await idx.stats()
    assert stats["pending_outbox"] >= 0
    hits = await cog.search_active("阿策")
    assert any(h.object == "阿策" for h in hits)


async def test_cn07_cross_conversation_retrieval(engine, cog: CognitionStore, tmp_path: Path):
    """CN-07: 断言跨会话可检索（同一 DB）。"""
    store = ConversationStore(engine)

    async def emit(t: str, p: dict) -> None:
        pass

    runs = RunController(store, OfflineModel(), emit=emit, cognition=cog)
    s1 = await runs.send(conversation_id=None, text="我住在上海")
    task = runs._active.get(s1["run_id"])
    if task:
        await task.task
    await asyncio.sleep(0.05)
    active = await cog.list_active_assertions()
    assert any(a.predicate == "lives_in" and a.object == "上海" for a in active)
    s2 = await runs.send(conversation_id=None, text="你还记得什么")
    task2 = runs._active.get(s2["run_id"])
    if task2:
        await task2.task
    assert s2["conversation_id"] != s1["conversation_id"]
    hits = await cog.search_active("上海")
    assert any(h.predicate == "lives_in" for h in hits)


async def test_cn08_shared_story(engine, cog: CognitionStore) -> None:
    """CN-08: 共同活动规则触发版本递增。"""
    act = ActivityStore(engine)
    store = ConversationStore(engine)
    events: list[tuple[str, dict]] = []

    async def emit(t: str, p: dict) -> None:
        events.append((t, p))

    runs = RunController(store, OfflineModel(), emit=emit, cognition=cog, activity=act)
    s = await runs.send(conversation_id=None, text="我们一起写个故事吧")
    t = runs._active.get(s["run_id"])
    if t:
        await t.task
    projects = await act.list_projects()
    assert any(p["current_version"] >= 1 for p in projects)
