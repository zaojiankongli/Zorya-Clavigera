from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

Graphs = dict[str, dict[str, Any]]


def _graphs_from_rows(rows) -> Graphs:  # type: ignore[no-untyped-def]
    ownership: dict[str, dict[str, str]] = {}
    knowledge: dict[str, list[str]] = {}
    relations: dict[str, dict[str, int]] = {}
    spread: dict[str, dict[str, Any]] = {}
    for row in rows:
        item_id = str(row["item_id"])
        owner = str(row["owner"] or "user")
        subject = str(row["subject"] or "user")
        try:
            audience = list(json.loads(str(row["audience_json"] or "[]")))
        except ValueError:
            audience = []
        ownership[item_id] = {"owner": owner, "subject": subject}
        knowledge[item_id] = audience
        relation = str(row["relation"] or "familiar")
        relations.setdefault(subject, {})
        relations[subject][relation] = relations[subject].get(relation, 0) + 1
        spread[item_id] = {
            "context": str(row["context"] or "private"),
            "audience": audience,
            "sensitivity": str(row["sensitivity"] or "normal"),
            "role": str(row["role"] or "friend"),
        }
    return {
        "ownership": ownership,
        "knowledge": knowledge,
        "relations": relations,
        "spread": spread,
    }


async def build_native_graphs(engine: AsyncEngine) -> Graphs:
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT item_id, owner, subject, audience_json, context, "
                    "relation, sensitivity, role FROM memory_scope_map"
                )
            )
        ).mappings().all()
    return _graphs_from_rows(rows)


async def build_independent_graphs(db_path: str | Path) -> Graphs:
    engine = create_async_engine(f"sqlite+aiosqlite:///{Path(db_path)}")
    try:
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT id AS item_id, extra FROM memory_items "
                        "WHERE state = 'active'"
                    )
                )
            ).mappings().all()
    finally:
        await engine.dispose()
    converted: list[dict[str, Any]] = []
    for row in rows:
        extra = row["extra"]
        try:
            payload = json.loads(extra) if isinstance(extra, str) else (extra or {})
        except ValueError:
            payload = {}
        tags = payload.get("scope_tags") if isinstance(payload, dict) else None
        tags = tags if isinstance(tags, dict) else {}
        converted.append(
            {
                "item_id": str(row["item_id"]),
                "owner": str(tags.get("owner") or "user"),
                "subject": str(tags.get("subject") or "user"),
                "audience_json": json.dumps(
                    tags.get("audience") or ["private"], ensure_ascii=False
                ),
                "context": str(tags.get("context") or "private"),
                "relation": str(tags.get("relation") or "familiar"),
                "sensitivity": str(tags.get("sensitivity") or "normal"),
                "role": str(tags.get("role") or "friend"),
            }
        )
    return _graphs_from_rows(converted)
