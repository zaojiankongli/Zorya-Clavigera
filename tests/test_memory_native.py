from __future__ import annotations

from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.memory.contract import (
    ForgetRequest,
    MemoryCandidate,
    MemoryEvent,
    MemoryQuery,
)
from sora.memory.providers.native.provider import NativeMemoryProvider
from sora.store import apply_migrations, create_engine


@pytest_asyncio.fixture
async def memory(tmp_path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    provider = NativeMemoryProvider(engine)
    await provider.open()
    yield provider
    await provider.close()


async def _remember(
    memory: NativeMemoryProvider,
    narrative: str,
    value: str,
    scope: str = "private",
    subject: str = "用户",
) -> str | None:
    evidence_id = await memory.observe(
        MemoryEvent(kind="turn", source="test", payload={"text": narrative})
    )
    return await memory.remember(
        MemoryCandidate(
            type="fact",
            scope=scope,
            privacy="private",
            claim={
                "subject": subject,
                "predicate": "喜欢",
                "object": "饮料",
                "value": value,
            },
            narrative=narrative,
            source=evidence_id,
        )
    )


@pytest.mark.asyncio
async def test_remember_and_recall_fact(memory) -> None:
    item_id = await _remember(memory, "用户喜欢喝咖啡", "咖啡")
    assert item_id is not None
    result = await memory.recall(MemoryQuery(text="咖啡", scope="private"))
    assert result.hits
    assert "咖啡" in result.hits[0].item["narrative"]


@pytest.mark.asyncio
async def test_scope_isolation(memory) -> None:
    private_id = await _remember(memory, "用户喜欢喝咖啡", "咖啡", "private")
    group_id = await _remember(
        memory, "群友喜欢喝茶", "茶", "group:1", subject="群友"
    )
    private_hits = await memory.recall(MemoryQuery(text="喜欢", scope="private"))
    group_hits = await memory.recall(MemoryQuery(text="喜欢", scope="group:1"))
    assert [hit.item["id"] for hit in private_hits.hits] == [private_id]
    assert [hit.item["id"] for hit in group_hits.hits] == [group_id]


@pytest.mark.asyncio
async def test_forget_removes_assertion(memory) -> None:
    item_id = await _remember(memory, "用户喜欢喝咖啡", "咖啡")
    assert item_id is not None
    result = await memory.forget(ForgetRequest(ids=(item_id,)))
    assert result.removed == 1
    hits = await memory.recall(MemoryQuery(text="咖啡", scope="private"))
    assert not hits.hits


@pytest.mark.asyncio
async def test_episode_remember_and_recall(memory) -> None:
    evidence_id = await memory.observe(
        MemoryEvent(kind="turn", source="test", payload={"text": "那天一起喝咖啡"})
    )
    item_id = await memory.remember(
        MemoryCandidate(
            type="episode",
            scope="private",
            privacy="private",
            claim={},
            narrative="一起喝咖啡",
            source=evidence_id,
        )
    )
    assert item_id is not None
    result = await memory.recall(MemoryQuery(text="咖啡", scope="private"))
    assert any(hit.item["type"] == "episode" for hit in result.hits)


@pytest.mark.asyncio
async def test_decay_forgets_expired_items(memory) -> None:
    evidence_id = await memory.observe(
        MemoryEvent(kind="turn", source="test", payload={"text": "用户喜欢喝咖啡"})
    )
    item_id = await memory.remember(
        MemoryCandidate(
            type="fact",
            scope="private",
            privacy="private",
            claim={
                "subject": "用户",
                "predicate": "喜欢",
                "object": "饮料",
                "value": "咖啡",
            },
            narrative="用户喜欢喝咖啡",
            source=evidence_id,
        )
    )
    assert item_id is not None
    async with memory._engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE evidence_events SET occurred_at = :ts WHERE id = :id"
            ),
            {
                "id": evidence_id,
                "ts": datetime(2024, 1, 1, tzinfo=UTC).isoformat(),
            },
        )
    report = await memory.decay(datetime.now(UTC))
    assert report["archived"] >= 1
    hits = await memory.recall(MemoryQuery(text="咖啡", scope="private"))
    assert not hits.hits


@pytest.mark.asyncio
async def test_consolidate_creates_episode_once(memory) -> None:
    for index in range(3):
        await memory.observe(
            MemoryEvent(
                kind="turn",
                source="test",
                payload={"text": f"聊到话题{index}"},
            )
        )
    first = await memory.consolidate("private", datetime.now(UTC))
    assert first.episodes_created == 1
    second = await memory.consolidate("private", datetime.now(UTC))
    assert second.episodes_created == 0


@pytest.mark.asyncio
async def test_stats_count_items(memory) -> None:
    await _remember(memory, "用户喜欢喝咖啡", "咖啡")
    stats = await memory.stats()
    assert stats.items == 1
    assert stats.by_scope.get("private") == 1
