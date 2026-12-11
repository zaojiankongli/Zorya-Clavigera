from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from sora.memory.contract import MemoryCandidate, MemoryPort
from sora.memory.record import record_from_row


async def export_independent(db_path: str | Path) -> list[dict[str, Any]]:
    """独立库的可移植记录：把 active 记忆对象导出成导入路径认识的记录。"""
    engine = create_async_engine(f"sqlite+aiosqlite:///{Path(db_path)}")
    try:
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT type, scope, privacy, subject, predicate, "
                        "object, value, narrative, source, confidence "
                        "FROM memory_items WHERE state = 'active'"
                    )
                )
            ).mappings().all()
    finally:
        await engine.dispose()
    records: list[dict[str, Any]] = []
    for row in rows:
        normalized = record_from_row(dict(row))
        records.append(
            {
                "type": str(normalized["type"] or "fact"),
                "scope": str(normalized["scope"] or "private"),
                "privacy": str(normalized["privacy"] or "private"),
                "claim": {
                    "subject": str(normalized["subject"] or ""),
                    "predicate": str(normalized["predicate"] or ""),
                    "object": str(normalized["object"] or ""),
                    "value": str(normalized["value"] or normalized["object"] or ""),
                },
                "narrative": str(normalized["narrative"] or ""),
                "source": "",
                "confidence": float(normalized["confidence"] or 0.0),
            }
        )
    return records


async def import_records(
    provider: MemoryPort, records: list[dict[str, Any]]
) -> dict[str, int]:
    """把导出记录写进当前 provider，一条一条记。"""
    imported = 0
    for record in records:
        candidate = MemoryCandidate(**record)
        item_id = await provider.remember(candidate)
        if item_id is not None:
            imported += 1
    return {"imported": imported, "total": len(records)}
