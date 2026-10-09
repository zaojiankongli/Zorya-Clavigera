from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

RELIABILITY = {
    "explicit": 0.95,
    "system": 0.9,
    "tool": 0.7,
    "sensor": 0.5,
    "external": 0.6,
    "inference": 0.35,
    "internal": 0.85,
}


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class EntityRegistry:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def resolve_or_create(
        self, label: str, *, entity_type: str = "person", source_evidence_id: str | None = None
    ) -> dict[str, Any]:
        lab = label.strip()
        if not lab:
            raise ValueError("empty label")
        now = _utc_now()
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT e.entity_id, e.entity_type, e.canonical_label, e.lifecycle_status
                        FROM entity_aliases a
                        JOIN entities e ON e.entity_id = a.entity_id
                        WHERE a.alias = :alias AND e.lifecycle_status = 'active'
                        """
                    ),
                    {"alias": lab},
                )
            ).first()
            if row is not None:
                return {
                    "entity_id": row[0],
                    "entity_type": row[1],
                    "canonical_label": row[2],
                    "created": False,
                }
            eid = str(uuid.uuid4())
            await conn.execute(
                text(
                    """
                    INSERT INTO entities
                        (entity_id, entity_type, canonical_label, lifecycle_status,
                         merged_into, created_at, revision)
                    VALUES (:id, :type, :label, 'active', NULL, :ts, 1)
                    """
                ),
                {"id": eid, "type": entity_type, "label": lab, "ts": now},
            )
            # The alias row is one derivation event; its evidence is what the
            # forget closure deletes on (0038). NULL keeps the write legal for
            # IPC/existing callers -- such aliases never close via propagation.
            await conn.execute(
                text(
                    "INSERT INTO entity_aliases (alias, entity_id, source_evidence_id) "
                    "VALUES (:a, :id, :ev)"
                ),
                {"a": lab, "id": eid, "ev": source_evidence_id},
            )
        return {
            "entity_id": eid,
            "entity_type": entity_type,
            "canonical_label": lab,
            "created": True,
        }

    async def candidates_for(self, text_value: str, *, limit: int = 3) -> list[dict[str, str]]:
        """Lexical entity candidates. No embedding lookup."""
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT e.entity_id, e.canonical_label, a.alias
                        FROM entity_aliases a
                        JOIN entities e ON e.entity_id = a.entity_id
                        WHERE e.lifecycle_status = 'active' AND instr(:q, a.alias) > 0
                        ORDER BY length(a.alias) DESC
                        LIMIT :lim
                        """
                    ),
                    {"q": text_value, "lim": limit},
                )
            ).all()
        return [
            {"entity_id": row[0], "label": row[1], "alias": row[2], "route": "fts_alias"}
            for row in rows
        ]

    async def add_alias(
        self, entity_id: str, alias: str, *, source_evidence_id: str | None = None
    ) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT OR IGNORE INTO entity_aliases "
                    "(alias, entity_id, source_evidence_id) VALUES (:a, :id, :ev)"
                ),
                {"a": alias.strip(), "id": entity_id, "ev": source_evidence_id},
            )

    async def merge(self, from_id: str, to_id: str) -> bool:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE entities
                    SET lifecycle_status = 'merged', merged_into = :to
                    WHERE entity_id = :from
                    """
                ),
                {"to": to_id, "from": from_id},
            )
            await conn.execute(
                text("UPDATE entity_aliases SET entity_id = :to WHERE entity_id = :from"),
                {"to": to_id, "from": from_id},
            )
        return True


class AttentionStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def set_focus(self, **slots: Any) -> dict[str, Any]:
        now = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO attention_focus (id, focus_json, updated_at)
                    VALUES (1, :j, :ts)
                    ON CONFLICT(id) DO UPDATE SET focus_json = :j, updated_at = :ts
                    """
                ),
                {"j": json.dumps(slots, ensure_ascii=False), "ts": now},
            )
        return dict(slots)

    async def get_focus(self) -> dict[str, Any]:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT focus_json, updated_at FROM attention_focus WHERE id = 1")
                )
            ).first()
        if row is None:
            return {}
        data = json.loads(row[0] or "{}")
        data["updated_at"] = row[1]
        return data


class Perception:
    @staticmethod
    def reliability(source_kind: str) -> float:
        return RELIABILITY.get(source_kind, 0.3)

    async def record(
        self, engine: AsyncEngine, *, source_kind: str, content: str, source_ref: str | None = None
    ) -> str:
        oid = str(uuid.uuid4())
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO observations
                        (observation_id, source_kind, source_ref, content, reliability,
                         captured_at, valid_until)
                    VALUES (:id, :kind, :ref, :content, :rel, :ts, NULL)
                    """
                ),
                {
                    "id": oid,
                    "kind": source_kind,
                    "ref": source_ref,
                    "content": content,
                    "rel": self.reliability(source_kind),
                    "ts": _utc_now(),
                },
            )
        return oid


class Metacognition:
    """Task-level calibration: answer vs clarify vs abstain (C0)."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def assess(
        self, *, query: str, hit_count: int, top_confidence: float = 0.0
    ) -> dict[str, Any]:
        if hit_count <= 0:
            band, quality, action = "low", "none", "abstain"
        elif top_confidence >= 0.9 and hit_count >= 1:
            band, quality, action = "high", "explicit_user_statement", "answer"
        else:
            band, quality, action = "medium", "partial", "clarify"
        claim_id = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO confidence_claims
                        (claim_id, claim_type, target_ref, probability_band,
                         evidence_quality, decided_action, created_at)
                    VALUES (:id, 'retrieval', :target, :band, :q, :action, :ts)
                    """
                ),
                {
                    "id": claim_id,
                    "target": query[:200],
                    "band": band,
                    "q": quality,
                    "action": action,
                    "ts": _utc_now(),
                },
            )
        return {
            "claim_id": claim_id,
            "probability_band": band,
            "evidence_quality": quality,
            "decided_action": action,
        }

    async def last_claims(self, limit: int = 10) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT claim_id, probability_band, evidence_quality,
                               decided_action, target_ref, created_at
                        FROM confidence_claims
                        ORDER BY created_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"lim": limit},
                )
            ).all()
        return [
            {
                "claim_id": r[0],
                "probability_band": r[1],
                "evidence_quality": r[2],
                "decided_action": r[3],
                "target_ref": r[4],
                "created_at": r[5],
            }
            for r in rows
        ]
