from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.memory.contract import MemoryCandidate, MemoryEvent, MemoryQuery
from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.memory.providers.native.provider import NativeMemoryProvider
from sora.memory.transfer import export_independent, export_native, import_records
from sora.store import apply_migrations, create_engine


@pytest_asyncio.fixture
async def providers(tmp_path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    native = NativeMemoryProvider(engine)
    await native.open()
    independent = IndependentMemoryProvider(tmp_path / "memory-independent.db")
    await independent.open()
    yield engine, native, independent
    await native.close()
    await independent.close()


@pytest.mark.asyncio
async def test_export_native_and_import_independent(providers) -> None:
    engine, native, independent = providers
    evidence_id = await native.observe(
        MemoryEvent(kind="turn", source="test", payload={"text": "用户喜欢喝咖啡"})
    )
    await native.remember(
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
            narrative="用户喜欢喝咖啡",
            source=evidence_id,
            confidence=0.9,
        )
    )
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO relationship_agreements "
                "(agreement_id, text, status, source, created_at) "
                "VALUES ('a1', '一起看日出', 'active', 'user', :ts)"
            ),
            {"ts": "2026-01-01T00:00:00+00:00"},
        )
        await conn.execute(
            text(
                "INSERT INTO prospective_intentions "
                "(intention_id, cue, action, status, created_at, updated_at) "
                "VALUES ('i1', '周末', '去爬山', 'open', :ts, :ts)"
            ),
            {"ts": "2026-01-01T00:00:00+00:00"},
        )
        await conn.execute(
            text(
                "INSERT INTO mood_state (id, valence, arousal, updated_at) "
                "VALUES (1, 0.6, 0.4, :ts)"
            ),
            {"ts": "2026-01-01T00:00:00+00:00"},
        )
        await conn.execute(
            text(
                "INSERT INTO relationship_state "
                "(id, trust, familiarity, updated_at) VALUES (1, 0.7, 0.3, :ts)"
            ),
            {"ts": "2026-01-01T00:00:00+00:00"},
        )
    records = await export_native(engine)
    assert any(record["narrative"].endswith("=咖啡") for record in records)
    assert any(record["type"] == "relationship" for record in records)
    assert any(record["type"] == "plan" for record in records)
    assert any(record["type"] == "emotion" for record in records)
    report = await import_records(independent, records)
    assert report["imported"] >= 1
    result = await independent.recall(MemoryQuery(text="咖啡", scope="private"))
    assert result.hits


@pytest.mark.asyncio
async def test_export_independent_and_import_native(providers, tmp_path) -> None:
    engine, native, independent = providers
    await independent.remember(
        MemoryCandidate(
            type="fact",
            scope="private",
            privacy="private",
            claim={
                "subject": "用户",
                "predicate": "喜欢",
                "object": "西湖",
                "value": "西湖",
            },
            narrative="用户喜欢西湖",
            source="test",
            confidence=0.9,
        )
    )
    records = await export_independent(tmp_path / "memory-independent.db")
    assert any("西湖" in record["narrative"] for record in records)
    report = await import_records(native, records)
    assert report["imported"] >= 1
    found = await native.recall(MemoryQuery(text="西湖", scope="private"))
    assert found.hits
