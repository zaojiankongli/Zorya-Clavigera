from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from sora.memory.contract import MemoryCandidate, MemoryPort
from sora.memory.record import record_from_row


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
        mood = (
            await conn.execute(
                text("SELECT valence, arousal FROM mood_state WHERE id = 1")
            )
        ).mappings().first()
        relationship = (
            await conn.execute(
                text(
                    "SELECT trust, familiarity, boundary_json "
                    "FROM relationship_state WHERE id = 1"
                )
            )
        ).mappings().first()
        relationship_events = (
            await conn.execute(
                text(
                    "SELECT kind, reason, created_at FROM relationship_events "
                    "ORDER BY created_at DESC LIMIT 20"
                )
            )
        ).mappings().all()
        emotion_episodes = (
            await conn.execute(
                text(
                    "SELECT labels_json, valence, arousal, started_at "
                    "FROM emotion_episodes WHERE status = 'active' "
                    "ORDER BY started_at DESC LIMIT 20"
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
    if mood is not None:
        records.append(
            {
                "type": "emotion",
                "scope": "private",
                "privacy": "private",
                "claim": {
                    "subject": "她",
                    "predicate": "心情",
                    "object": "当前心情",
                    "value": "当前心情",
                },
                "narrative": (
                    f"心情：愉悦度{float(mood['valence']):.2f}，"
                    f"唤醒度{float(mood['arousal']):.2f}"
                ),
                "source": "",
                "confidence": 0.9,
            }
        )
    if relationship is not None:
        records.append(
            {
                "type": "relationship",
                "scope": "private",
                "privacy": "private",
                "claim": {
                    "subject": "关系",
                    "predicate": "状态",
                    "object": "当前关系",
                    "value": "当前关系",
                },
                "narrative": (
                    f"关系状态：信任{float(relationship['trust']):.2f}，"
                    f"熟悉{float(relationship['familiarity']):.2f}"
                ),
                "source": "",
                "confidence": 0.9,
            }
        )
    for row in relationship_events:
        records.append(
            {
                "type": "relationship",
                "scope": "private",
                "privacy": "private",
                "claim": {
                    "subject": "关系",
                    "predicate": "事件",
                    "object": str(row["kind"] or ""),
                    "value": str(row["reason"] or ""),
                },
                "narrative": f"关系事件：{row['kind']}，{row['reason']}",
                "source": "",
                "confidence": 0.9,
            }
        )
    for row in emotion_episodes:
        records.append(
            {
                "type": "emotion",
                "scope": "private",
                "privacy": "private",
                "claim": {
                    "subject": "她",
                    "predicate": "情绪",
                    "object": str(row["labels_json"] or ""),
                    "value": str(row["labels_json"] or ""),
                },
                "narrative": (
                    f"情绪片段：{row['labels_json']}，"
                    f"愉悦度{float(row['valence']):.2f}"
                ),
                "source": "",
                "confidence": 0.8,
            }
        )
    return records


NATIVE_TYPES = frozenset(
    {"fact", "relationship", "plan", "self", "emotion", "skill", "episode"}
)


async def export_independent(db_path: str | Path) -> list[dict[str, Any]]:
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
        item_type = str(normalized["type"] or "fact")
        if item_type not in NATIVE_TYPES:
            item_type = "fact"
        records.append(
            {
                "type": item_type,
                "scope": str(normalized["scope"] or "private"),
                "privacy": str(normalized["privacy"] or "private"),
                "claim": {
                    "subject": str(normalized["subject"] or ""),
                    "predicate": str(normalized["predicate"] or ""),
                    "object": str(normalized["object"] or ""),
                    "value": str(
                        normalized["value"] or normalized["object"] or ""
                    ),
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
    imported = 0
    for record in records:
        candidate = MemoryCandidate(**record)
        item_id = await provider.remember(candidate)
        if item_id is not None:
            imported += 1
    return {"imported": imported, "total": len(records)}
