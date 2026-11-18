from __future__ import annotations

from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.memory.contract import MemoryCandidate, MemoryEvent
from sora.memory.providers.independent.provider import IndependentMemoryProvider


@pytest_asyncio.fixture
async def provider(tmp_path):
    instance = IndependentMemoryProvider(tmp_path / "memory.db")
    await instance.open()
    yield instance
    await instance.close()


def _candidate(value: str = "茶") -> MemoryCandidate:
    return MemoryCandidate(
        type="fact",
        scope="private",
        privacy="private",
        claim={
            "subject": "用户",
            "predicate": "喜欢",
            "object": value,
            "value": value,
        },
        narrative=f"用户喜欢{value}",
        source="test",
        confidence=0.9,
    )


async def _count(provider: IndependentMemoryProvider, table: str) -> int:
    async with provider._engine.connect() as conn:
        return int(
            (
                await conn.execute(text(f"SELECT COUNT(*) FROM {table}"))
            ).scalar_one()
        )


@pytest.mark.asyncio
async def test_maintenance_processes_the_forget_queue(provider) -> None:
    item_id = await provider.remember(_candidate())
    assert item_id is not None
    await provider.queue_forget(item_id, "用户要求忘记")

    report = await provider.maintain(datetime.now(UTC))

    assert report["forgot"] == 1
    async with provider._engine.connect() as conn:
        state = (
            await conn.execute(
                text("SELECT state FROM memory_items WHERE id = :id"),
                {"id": item_id},
            )
        ).scalar_one()
        status = (
            await conn.execute(
                text("SELECT status FROM memory_forget_queue")
            )
        ).scalar_one()
    assert state == "forgotten"
    assert status == "done"


@pytest.mark.asyncio
async def test_maintenance_retries_short_term_candidates(provider) -> None:
    await provider._store.add_short_term(_candidate())
    assert await _count(provider, "memory_short_term") == 1

    report = await provider.maintain(datetime.now(UTC))

    assert report["retried_short_term"] == 1
    assert await _count(provider, "memory_short_term") == 0
    stats = await provider.stats()
    assert stats.items == 1


@pytest.mark.asyncio
async def test_maintenance_consolidates_pending_scopes(provider) -> None:
    await provider.observe(
        MemoryEvent(
            kind="turn",
            source="test",
            scope="group:1",
            payload={"text": "群里一起讨论晚饭"},
        )
    )
    assert await _count(provider, "memory_consolidation_queue") == 1

    report = await provider.maintain(datetime.now(UTC))

    assert report["consolidated"] == 1
    stats = await provider.stats()
    assert stats.by_scope.get("group:1") == 1
    assert await _count(provider, "memory_shared_events") == 1

@pytest.mark.asyncio
async def test_explicit_forget_goes_through_the_queue(provider) -> None:
    from sora.memory.contract import ForgetRequest

    item_id = await provider.remember(_candidate("普洱"))
    assert item_id is not None
    result = await provider.forget(ForgetRequest(ids=(item_id,)))
    assert result.removed == 1

    async with provider._engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT item_id, status FROM memory_forget_queue "
                    "WHERE item_id = :id"
                ),
                {"id": item_id},
            )
        ).all()
    assert [tuple(row) for row in rows] == [(item_id, "done")]
