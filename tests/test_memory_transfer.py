from __future__ import annotations

import pytest

from sora.memory.contract import MemoryCandidate, MemoryQuery
from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.memory.transfer import export_independent, import_records


@pytest.mark.asyncio
async def test_export_independent_and_import_again(tmp_path) -> None:
    """导出的记录能写回另一个独立库，内容不变。"""
    source = IndependentMemoryProvider(tmp_path / "source.db")
    await source.open()
    target = IndependentMemoryProvider(tmp_path / "target.db")
    await target.open()
    try:
        await source.remember(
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
        records = await export_independent(tmp_path / "source.db")
        assert any("西湖" in record["narrative"] for record in records)
        report = await import_records(target, records)
        assert report["imported"] >= 1
        found = await target.recall(MemoryQuery(text="西湖", scope="private"))
        assert found.hits
        assert "西湖" in str(found.hits[0].item["narrative"])
    finally:
        await source.close()
        await target.close()
