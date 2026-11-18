from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.memory.contract import MemoryCandidate, MemoryPort


async def export_native(engine: AsyncEngine) -> list[dict[str, Any]]:
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT a.id, a.subject, a.predicate, a.object, a.confidence, "
                    "a.source_evidence_id, m.scope, m.privacy "
                    "FROM assertions a "
                    "LEFT JOIN memory_scope_map m ON m.item_id = a.id "
                    "WHERE a.status = 'active'"
                )
            )
        ).mappings().all()
        episodes = (
            await conn.execute(
                text(
                    "SELECT e.id, e.title, e.subjective_summary, m.scope, m.privacy "
                    "FROM episodes e "
                    "LEFT JOIN memory_scope_map m ON m.item_id = e.id "
                    "WHERE e.status = 'active'"
                )
            )
        ).mappings().all()
        agreements = (
            await conn.execute(
                text(
                    "SELECT agreement_id, text FROM relationship_agreements "
                    "WHERE status = 'active'"
                )
            )
        ).mappings().all()
        intentions = (
            await conn.execute(
                text(
                    "SELECT intention_id, cue, action FROM prospective_intentions "
                    "WHERE status = 'open'"
                )
            )
        ).mappings().all()
    records: list[dict[str, Any]] = []
    for row in rows:
        object_value = str(row["object"] or "")
        records.append(
            {
                "type": "fact",
                "scope": str(row["scope"] or "private"),
                "privacy": str(row["privacy"] or "private"),
                "claim": {
                    "subject": str(row["subject"] or ""),
                    "predicate": str(row["predicate"] or ""),
                    "object": object_value,
                    "value": object_value,
                },
                "narrative": f"{row['subject']}:{row['predicate']}={row['object']}",
                "source": str(row["source_evidence_id"] or ""),
                "confidence": float(row["confidence"] or 0.0),
            }
        )
    for row in episodes:
        records.append(
            {
                "type": "episode",
                "scope": str(row["scope"] or "private"),
                "privacy": str(row["privacy"] or "private"),
                "claim": {},
                "narrative": str(row["subjective_summary"] or row["title"] or ""),
                "source": "",
                "confidence": 0.8,
            }
        )
    for row in agreements:
        text_value = str(row["text"] or "")
        records.append(
            {
                "type": "relationship",
                "scope": "private",
                "privacy": "private",
                "claim": {
                    "subject": "关系",
                    "predicate": "约定",
                    "object": text_value,
                    "value": text_value,
                },
                "narrative": f"约定：{text_value}",
                "source": "",
                "confidence": 0.9,
            }
        )
    for row in intentions:
        action = str(row["action"] or "")
        cue = str(row["cue"] or "")
        records.append(
            {
                "type": "plan",
                "scope": "private",
                "privacy": "private",
                "claim": {
                    "subject": "用户",
                    "predicate": "计划",
                    "object": action,
                    "value": action,
                },
                "narrative": f"计划：{action}（线索：{cue}）",
                "source": "",
                "confidence": 0.8,
            }
        )
    return records


async def import_records(
    provider: MemoryPort, records: list[dict[str, Any]]
) -> dict[str, int]:
    imported = 0
    for record in records:
        candidate = MemoryCandidate(**record)
        item_id = await provider.remember(candidate)
        if item_id is not None:
            imported += 1
    return {"imported": imported, "total": len(records)}
