from __future__ import annotations

import pytest
import pytest_asyncio

from sora.memory.contract import MemoryCandidate, MemoryEvent, MemoryQuery
from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.memory.providers.native.provider import NativeMemoryProvider
from sora.memory.transfer import export_native, import_records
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
    records = await export_native(engine)
    assert any(record["narrative"].endswith("=咖啡") for record in records)
    report = await import_records(independent, records)
    assert report["imported"] >= 1
    result = await independent.recall(MemoryQuery(text="咖啡", scope="private"))
    assert result.hits
