from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.memory.contract import MemoryCandidate
from sora.memory.providers.independent.provider import IndependentMemoryProvider


def _now():
    from datetime import UTC, datetime

    return datetime.now(UTC)

DESIGN_TABLES = (
    "memory_short_term",
    "memory_consolidation_queue",
    "memory_conflicts",
    "memory_people",
    "memory_shared_events",
    "memory_narratives",
    "memory_quality_metrics",
    "memory_forget_queue",
    "memory_suppressions",
)


@pytest_asyncio.fixture
async def provider(tmp_path):
    instance = IndependentMemoryProvider(tmp_path / "memory.db")
    await instance.open()
    yield instance
    await instance.close()


async def _count(provider, table: str) -> int:
    async with provider._engine.connect() as conn:
        return int(
            (
                await conn.execute(text(f"SELECT COUNT(*) FROM {table}"))
            ).scalar_one()
        )


async def _remember(provider, value: str, confidence: float) -> None:
    await provider.remember(
        MemoryCandidate(
            type="fact",
            scope="private",
            privacy="private",
            claim={
                "subject": "用户",
                "predicate": "喜欢",
                "object": "饮料",
                "value": value,
            },
            narrative=f"用户喜欢{value}",
            source="test",
            confidence=confidence,
        )
    )


@pytest.mark.asyncio
async def test_design_tables_exist(provider) -> None:
    async with provider._engine.connect() as conn:
        names = set(
            (
                await conn.execute(
                    text("SELECT name FROM sqlite_master WHERE type='table'")
                )
            ).scalars().all()
        )
    for table in DESIGN_TABLES:
        assert table in names


@pytest.mark.asyncio
async def test_conflict_people_quality_and_forget_queue(provider) -> None:
    await _remember(provider, "咖啡", 0.5)
    await _remember(provider, "茶", 0.9)
    async with provider._engine.connect() as conn:
        conflicts = (
            await conn.execute(
                text(
                    "SELECT kind, old_value, new_value FROM memory_conflicts"
                )
            )
        ).all()
    assert [row[0] for row in conflicts] == ["supersede"]
    assert conflicts[0][1] == "咖啡"
    assert conflicts[0][2] == "茶"

    await provider.remember(
        MemoryCandidate(
            type="relationship",
            scope="private",
            privacy="private",
            claim={
                "subject": "关系",
                "predicate": "约定",
                "object": "一起看日出",
                "value": "一起看日出",
            },
            narrative="约定一起看日出",
            source="test",
        )
    )
    async with provider._engine.connect() as conn:
        people = (
            await conn.execute(text("SELECT name, relation FROM memory_people"))
        ).all()
    assert [tuple(row) for row in people] == [("一起看日出", "约定")]

    await provider.stats()
    async with provider._engine.connect() as conn:
        metrics = {
            str(row[0]): float(row[1])
            for row in (
                await conn.execute(
                    text("SELECT metric, value FROM memory_quality_metrics")
                )
            ).all()
        }
    assert metrics.get("items") == 2.0

    await provider.queue_forget("item-x", "test")
    assert await _count(provider, "memory_forget_queue") == 1

@pytest.mark.asyncio
async def test_consolidate_writes_narrative(provider) -> None:
    from sora.memory.contract import MemoryEvent

    for index in range(2):
        await provider.observe(
            MemoryEvent(
                kind="turn",
                source="test",
                payload={"text": f"一起散步{index}"},
            )
        )
    report = await provider.consolidate("private", _now())
    assert report.episodes_created == 1
    async with provider._engine.connect() as conn:
        narratives = (
            await conn.execute(
                text("SELECT theme, summary FROM memory_narratives")
            )
        ).all()
    assert len(narratives) == 1
    assert narratives[0][0] == "private"
    assert "一起散步" in narratives[0][1]

@pytest.mark.asyncio
async def test_short_term_buffer_and_consolidation_queue(provider) -> None:
    from sora.memory.contract import MemoryEvent

    await _remember(provider, "咖啡", 0.9)
    assert await _count(provider, "memory_short_term") == 0

    for index in range(2):
        await provider.observe(
            MemoryEvent(
                kind="turn",
                source="test",
                payload={"text": f"一起散步{index}"},
            )
        )
    assert await _count(provider, "memory_consolidation_queue") == 2

    await provider.consolidate("private", _now())
    async with provider._engine.connect() as conn:
        done = int(
            (
                await conn.execute(
                    text(
                        "SELECT COUNT(*) FROM memory_consolidation_queue "
                        "WHERE status = 'done'"
                    )
                )
            ).scalar_one()
        )
    assert done == 2

@pytest.mark.asyncio
async def test_consolidate_covers_group_scope(provider) -> None:
    from sora.memory.contract import MemoryEvent

    await provider.observe(
        MemoryEvent(
            kind="turn",
            source="group_chat",
            scope="group:1",
            payload={"text": "群里一起讨论晚饭"},
        )
    )
    report = await provider.consolidate("*", _now())
    assert report.episodes_created == 1
    stats = await provider.stats()
    assert stats.by_scope.get("group:1") == 1
    assert stats.by_type.get("episode") == 1