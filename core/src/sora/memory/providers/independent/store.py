from __future__ import annotations

import json
import math
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.predicates import MULTI_VALUED_PREDICATES
from sora.memory.audit import stats as audit_stats
from sora.memory.buffer import DEFAULT_TTL_S
from sora.memory.conflict import ConflictDecision, ConflictKind, classify
from sora.memory.contract import (
    ForgetRequest,
    MemoryCandidate,
    MemoryEvent,
    MemoryQuery,
    MemoryStats,
)
from sora.memory.forget import age_days, half_life_days, plan_decay
from sora.memory.meta import record_quality
from sora.memory.providers.independent.schema import ensure_memory_tables
from sora.memory.retrieve import classify_intent, mmr, rerank
from sora.memory.scope import (
    AccessEngine,
    MemoryScope,
    Projection,
    scope_from_short,
)
from sora.memory.text import bigram_overlap, token_set


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _tokens(value: str) -> set[str]:
    return token_set(value)


def _cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)



def _half_life(profile: str) -> float:
    return half_life_days(profile)


def _age_days(stamp: str | None) -> float:
    return age_days(stamp, datetime.now(UTC))




class IndependentMemoryStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._access = AccessEngine()
        self._projection = Projection()

    async def ensure_schema(self) -> None:
        async with self._engine.begin() as conn:
            await ensure_memory_tables(conn)

    async def add_event(self, event: MemoryEvent, event_id: str | None = None) -> str:
        eid = event_id or event.event_id or str(uuid.uuid4())
        occurred = (event.occurred_at or datetime.now(UTC)).isoformat()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT OR IGNORE INTO memory_events
                        (id, kind, source, scope, privacy, occurred_at, recorded_at,
                         payload, consolidated)
                    VALUES
                        (:id, :kind, :source, :scope, :privacy, :occurred, :recorded,
                         :payload, 0)
                    """
                ),
                {
                    "id": eid,
                    "kind": event.kind,
                    "source": event.source,
                    "scope": event.scope,
                    "privacy": event.privacy,
                    "occurred": occurred,
                    "recorded": _utc_now(),
                    "payload": json.dumps(event.payload, ensure_ascii=False),
                },
            )
            await conn.execute(
                text(
                    "INSERT INTO memory_consolidation_queue "
                    "(id, scope, event_id, created_at, updated_at) "
                    "VALUES (:id, :scope, :event_id, :ts, :ts)"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "scope": event.scope,
                    "event_id": eid,
                    "ts": _utc_now(),
                },
            )
        return eid

    async def add_short_term(
        self, candidate: MemoryCandidate, *, now: datetime | None = None
    ) -> str:
        short_id = str(uuid.uuid4())
        now = now or datetime.now(UTC)
        expires = (now + timedelta(seconds=DEFAULT_TTL_S)).isoformat()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO memory_short_term "
                    "(id, scope, payload, created_at, expires_at) "
                    "VALUES (:id, :scope, :payload, :created_at, :expires_at)"
                ),
                {
                    "id": short_id,
                    "scope": candidate.scope,
                    "payload": json.dumps(
                        {
                            "type": candidate.type,
                            "scope": candidate.scope,
                            "privacy": candidate.privacy,
                            "claim": candidate.claim,
                            "narrative": candidate.narrative,
                            "source": candidate.source,
                            "confidence": candidate.confidence,
                        },
                        ensure_ascii=False,
                    ),
                    "created_at": now.isoformat(),
                    "expires_at": expires,
                },
            )
        return short_id

    async def delete_short_term(self, short_id: str) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM memory_short_term WHERE id = :id"),
                {"id": short_id},
            )

    async def expire_short_term(self, now: datetime) -> int:
        async with self._engine.begin() as conn:
            result = await conn.execute(
                text("DELETE FROM memory_short_term WHERE expires_at <= :now"),
                {"now": now.isoformat()},
            )
        return int(result.rowcount or 0)

    async def drain_short_term_candidates(self) -> list[dict[str, Any]]:
        async with self._engine.begin() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT id, payload FROM memory_short_term "
                        "ORDER BY created_at"
                    )
                )
            ).mappings().all()
            if rows:
                await conn.execute(
                    text(
                        "DELETE FROM memory_short_term WHERE id IN :ids"
                    ).bindparams(bindparam("ids", expanding=True)),
                    {"ids": [str(row["id"]) for row in rows]},
                )
        payloads: list[dict[str, Any]] = []
        for row in rows:
            payload = json.loads(str(row["payload"]))
            if not isinstance(payload, dict):
                raise ValueError(
                    f"short-term payload is not an object: {row['id']}"
                )
            payloads.append(payload)
        return payloads

    async def pending_forgets(self) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT id, item_id, reason FROM memory_forget_queue "
                        "WHERE status = 'pending' ORDER BY created_at"
                    )
                )
            ).mappings().all()
        return [dict(row) for row in rows]

    async def mark_forget_done(self, queue_id: str) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE memory_forget_queue SET status = 'done' "
                    "WHERE id = :id"
                ),
                {"id": queue_id},
            )

    async def pending_consolidation_scopes(self) -> list[str]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT DISTINCT scope FROM memory_consolidation_queue "
                        "WHERE status = 'pending' ORDER BY scope"
                    )
                )
            ).all()
        return [str(row[0]) for row in rows]

    async def _insert_conflict(
        self,
        conn,
        *,
        item_id: str,
        old_value: str,
        new_value: str,
        kind: str,
        created_at: str,
    ) -> None:  # type: ignore[no-untyped-def]
        await conn.execute(
            text(
                "INSERT INTO memory_conflicts "
                "(id, item_id, old_value, new_value, kind, created_at) "
                "VALUES (:id, :item_id, :old_value, :new_value, :kind, :ts)"
            ),
            {
                "id": str(uuid.uuid4()),
                "item_id": item_id,
                "old_value": old_value,
                "new_value": new_value,
                "kind": kind,
                "ts": created_at,
            },
        )

    async def list_conflicts(self, limit: int = 50) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT id, item_id, old_value, new_value, kind, "
                        "created_at FROM memory_conflicts "
                        "ORDER BY created_at DESC LIMIT :limit"
                    ),
                    {"limit": max(1, limit)},
                )
            ).mappings().all()
        return [dict(row) for row in rows]

    async def list_people(self, limit: int = 50) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT id, name, relation, scope, notes, created_at "
                        "FROM memory_people ORDER BY created_at DESC "
                        "LIMIT :limit"
                    ),
                    {"limit": max(1, limit)},
                )
            ).mappings().all()
        return [dict(row) for row in rows]

    async def person_profile(self, person_id: str) -> dict[str, Any] | None:
        """一个人物条目加上他在同作用域里说过的事实。"""

        async with self._engine.connect() as conn:
            person = (
                await conn.execute(
                    text(
                        "SELECT id, name, relation, scope, notes, created_at "
                        "FROM memory_people WHERE id = :id"
                    ),
                    {"id": person_id},
                )
            ).mappings().one_or_none()
            if person is None:
                return None
            items = (
                await conn.execute(
                    text(
                        "SELECT id, type, narrative, subject, predicate, object, "
                        "confidence, recorded_at FROM memory_items "
                        "WHERE state = 'active' AND scope = :scope AND subject = :name "
                        "ORDER BY recorded_at DESC LIMIT 40"
                    ),
                    {"scope": person["scope"], "name": person["name"]},
                )
            ).mappings().all()
            shared = (
                await conn.execute(
                    text(
                        "SELECT id, title, summary, participants_json, occurred_at "
                        "FROM memory_shared_events "
                        "WHERE scope = :scope AND participants_json LIKE :name "
                        "ORDER BY COALESCE(occurred_at, created_at) DESC LIMIT 20"
                    ),
                    {"scope": person["scope"], "name": f'%"{person["name"]}"%'},
                )
            ).mappings().all()
        facts = [dict(row) for row in items]
        preferences: dict[str, list[str]] = {}
        for fact in facts:
            predicate = str(fact.get("predicate") or "")
            if predicate not in {"likes", "dislikes"}:
                continue
            value = str(fact.get("object") or "").strip()
            if value and value not in preferences.setdefault(predicate, []):
                preferences[predicate].append(value)
        return {
            "person": dict(person),
            "facts": facts,
            "fact_count": len(facts),
            "preferences": [
                {"predicate": key, "objects": values}
                for key, values in preferences.items()
            ],
            "shared_events": [dict(row) for row in shared],
            "shared_themes": await self.shared_event_themes(str(person["scope"])),
        }

    async def list_shared_events(self, limit: int = 50) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT id, title, summary, participants_json, "
                        "occurred_at, scope, created_at "
                        "FROM memory_shared_events "
                        "ORDER BY created_at DESC LIMIT :limit"
                    ),
                    {"limit": max(1, limit)},
                )
            ).mappings().all()
        return [dict(row) for row in rows]

    async def shared_event_themes(self, scope: str, limit: int = 20) -> list[dict[str, Any]]:
        """同一作用域里按标题聚合的共同事件：跨天也算同一主题。"""

        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT title, count(*) AS times, "
                        "max(COALESCE(occurred_at, created_at)) AS latest "
                        "FROM memory_shared_events WHERE scope = :scope "
                        "GROUP BY title ORDER BY times DESC, latest DESC LIMIT :limit"
                    ),
                    {"scope": scope, "limit": max(1, limit)},
                )
            ).mappings().all()
        return [dict(row) for row in rows]

    async def list_narratives(self, limit: int = 50) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT id, theme, summary, item_ids_json, version, "
                        "created_at FROM memory_narratives "
                        "ORDER BY created_at DESC LIMIT :limit"
                    ),
                    {"limit": max(1, limit)},
                )
            ).mappings().all()
        return [dict(row) for row in rows]

    async def list_quality_metrics(self) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT metric, value, updated_at "
                        "FROM memory_quality_metrics ORDER BY metric"
                    )
                )
            ).mappings().all()
        return [dict(row) for row in rows]

    async def record_quality_metric(self, metric: str, value: float) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT OR REPLACE INTO memory_quality_metrics "
                    "(metric, value, updated_at) VALUES (:metric, :value, :ts)"
                ),
                {"metric": metric, "value": value, "ts": _utc_now()},
            )

    async def queue_forget(self, item_id: str, reason: str = "") -> str:
        queue_id = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO memory_forget_queue "
                    "(id, item_id, reason, created_at) "
                    "VALUES (:id, :item_id, :reason, :ts)"
                ),
                {
                    "id": queue_id,
                    "item_id": item_id,
                    "reason": reason,
                    "ts": _utc_now(),
                },
            )
        return queue_id

    async def remember_person(
        self, name: str, relation: str, scope: str, notes: str = ""
    ) -> str:
        """同一个人在同一作用域只留一行：再来一条就更新备注。"""

        async with self._engine.begin() as conn:
            existing = (
                await conn.execute(
                    text(
                        "SELECT id FROM memory_people "
                        "WHERE scope = :scope AND name = :name LIMIT 1"
                    ),
                    {"scope": scope, "name": name},
                )
            ).first()
            if existing is not None:
                person_id = str(existing[0])
                await conn.execute(
                    text(
                        "UPDATE memory_people SET notes = :notes, relation = :relation "
                        "WHERE id = :id"
                    ),
                    {"id": person_id, "notes": notes, "relation": relation},
                )
                return person_id
            person_id = str(uuid.uuid4())
            await conn.execute(
                text(
                    "INSERT INTO memory_people "
                    "(id, name, relation, scope, notes, created_at) "
                    "VALUES (:id, :name, :relation, :scope, :notes, :ts)"
                ),
                {
                    "id": person_id,
                    "name": name,
                    "relation": relation,
                    "scope": scope,
                    "notes": notes,
                    "ts": _utc_now(),
                },
            )
        return person_id

    async def remember_shared_event(
        self,
        *,
        title: str,
        summary: str,
        participants: list[str],
        scope: str,
        occurred_at: str | None = None,
    ) -> str:
        """同一天同一标题只留一条共同事件，后来的内容并进摘要。"""

        day = (occurred_at or _utc_now())[:10]
        async with self._engine.begin() as conn:
            existing = (
                await conn.execute(
                    text(
                        "SELECT id, summary FROM memory_shared_events "
                        "WHERE scope = :scope AND title = :title "
                        "AND substr(COALESCE(occurred_at, created_at), 1, 10) = :day "
                        "LIMIT 1"
                    ),
                    {"scope": scope, "title": title, "day": day},
                )
            ).first()
            if existing is not None:
                merged = f"{existing[1]}；{summary}" if existing[1] else summary
                await conn.execute(
                    text(
                        "UPDATE memory_shared_events SET summary = :summary "
                        "WHERE id = :id"
                    ),
                    {"id": str(existing[0]), "summary": merged[-400:]},
                )
                return str(existing[0])
        return await self.record_shared_event(
            title, summary, participants, scope, occurred_at
        )

    async def record_shared_event(
        self,
        title: str,
        summary: str,
        participants: list[str],
        scope: str,
        occurred_at: str | None = None,
    ) -> str:
        event_id = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO memory_shared_events "
                    "(id, title, summary, participants_json, occurred_at, scope, "
                    "created_at) VALUES (:id, :title, :summary, :participants, "
                    ":occurred_at, :scope, :ts)"
                ),
                {
                    "id": event_id,
                    "title": title,
                    "summary": summary,
                    "participants": json.dumps(participants, ensure_ascii=False),
                    "occurred_at": occurred_at,
                    "scope": scope,
                    "ts": _utc_now(),
                },
            )
        return event_id

    async def record_narrative(
        self, theme: str, summary: str, item_ids: list[str]
    ) -> str:
        narrative_id = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO memory_narratives "
                    "(id, theme, summary, item_ids_json, created_at) "
                    "VALUES (:id, :theme, :summary, :item_ids, :ts)"
                ),
                {
                    "id": narrative_id,
                    "theme": theme,
                    "summary": summary,
                    "item_ids": json.dumps(item_ids, ensure_ascii=False),
                    "ts": _utc_now(),
                },
            )
        return narrative_id

    async def upsert_item(
        self,
        candidate: MemoryCandidate,
        *,
        vector: list[float] | None = None,
        model_name: str = "",
    ) -> str | None:
        claim = candidate.claim
        subject = claim.get("subject", "")
        predicate = claim.get("predicate", "")
        object_value = claim.get("object", "")
        value = claim.get("value", "")
        now = _utc_now()
        occurred = (candidate.occurred_at or datetime.now(UTC)).isoformat()
        # 单值槽位按 subject + predicate 找前一条，多值谓词才带上 object。
        # 「用户住在杭州」之后说「用户住在上海」，object 变了，按 object 找会
        # 找不到前一条，于是两个城市同时 active（2026-11-21 复测：native 返回
        # 0 条旧值，independent 仍返回旧值）。
        # 判据是检索词表里有这一条（`_PREDICATE_EMBED`）：没有进入词表的谓词
        # 不按单值处理——世界主张的 subject 与 predicate 全都一样，按单值会把
        # 后一条顶掉，一份分享的三句话只剩最后一条。
        from sora.cognition.retrieval import _PREDICATE_EMBED  # noqa: SLF001 - 词表就是判据
        multi_valued = predicate in MULTI_VALUED_PREDICATES or predicate not in _PREDICATE_EMBED
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT * FROM memory_items
                        WHERE scope = :scope AND type = :type
                          AND subject = :subject AND predicate = :predicate
                          AND (:multi = 0 OR object = :object) AND state = 'active'
                        ORDER BY version DESC, recorded_at DESC
                        LIMIT 1
                        """
                    ),
                    {
                        "scope": candidate.scope,
                        "type": candidate.type,
                        "subject": subject,
                        "predicate": predicate,
                        "object": object_value,
                        "multi": int(multi_valued),
                    },
                )
            ).mappings().first()
            decision = classify(
                new_value=value,
                old_value=(str(row["value"]) if row is not None else None),
                new_confidence=candidate.confidence,
                old_confidence=(
                    float(row["confidence"]) if row is not None else 0.0
                ),
                new_occurred_at=occurred,
                old_occurred_at=(
                    str(row["occurred_at"]) if row is not None else None
                ),
            )
            if (
                not multi_valued
                and row is not None
                and decision.kind == ConflictKind.CONTRADICT.value
            ):
                # 单值槽位换值是改写，不是两条并存的说法：「用户住在杭州」之后说
                # 「用户住在上海」，前者该退场。置信度相同时 classify 给的是
                # CONTRADICT（两条都 active），那是给多值谓词准备的语义。
                decision = ConflictDecision(
                    ConflictKind.SUPERSEDE.value, True, True, "single_valued_slot"
                )
            if row is not None and decision.kind in {
                ConflictKind.SUPERSEDE.value,
                ConflictKind.CONTRADICT.value,
            }:
                await self._insert_conflict(
                    conn,
                    item_id=str(row["id"]),
                    old_value=str(row["value"]),
                    new_value=value,
                    kind=decision.kind,
                    created_at=now,
                )
            if decision.kind == ConflictKind.REINFORCE.value and row is not None:
                await conn.execute(
                    text(
                        """
                        UPDATE memory_items
                        SET strength = :strength, recorded_at = :now
                        WHERE id = :id
                        """
                    ),
                    {
                        "strength": min(2.0, float(row["strength"]) + 0.1),
                        "now": now,
                        "id": row["id"],
                    },
                )
                return str(row["id"])
            if decision.kind == ConflictKind.NOOP.value:
                return str(row["id"]) if row is not None else None
            version = 1
            if row is not None and decision.supersede:
                await conn.execute(
                    text(
                        """
                        UPDATE memory_items
                        SET state = 'superseded', valid_to = :now
                        WHERE id = :id
                        """
                    ),
                    {"now": now, "id": row["id"]},
                )
                await conn.execute(
                    text(
                        """
                        INSERT OR IGNORE INTO memory_versions
                            (item_id, version, snapshot, created_at, reason)
                        VALUES (:item_id, :version, :snapshot, :created_at, :reason)
                        """
                    ),
                    {
                        "item_id": row["id"],
                        "version": int(row["version"]),
                        "snapshot": json.dumps(dict(row), ensure_ascii=False, default=str),
                        "created_at": now,
                        "reason": "superseded",
                    },
                )
                version = int(row["version"]) + 1
            extra_payload = dict(candidate.extra)
            if decision.kind == ConflictKind.CONTRADICT.value:
                extra_payload["conflict"] = True
            tags = candidate.scope_tags or scope_from_short(candidate.scope)
            extra_payload["scope_tags"] = {
                "owner": tags.owner,
                "subject": tags.subject,
                "audience": list(tags.audience),
                "context": tags.context,
                "relation": tags.relation,
                "sensitivity": tags.sensitivity,
                "inference": tags.inference,
                "retention": tags.retention,
                "role": tags.role,
                "device": tags.device,
            }
            item_id = str(uuid.uuid4())
            await conn.execute(
                text(
                    """
                    INSERT INTO memory_items
                        (id, type, scope, privacy, subject, predicate, object, value,
                         narrative, occurred_at, recorded_at, valid_from, valid_to,
                         source, confidence, strength, version, state, decay_profile,
                         extra)
                    VALUES
                        (:id, :type, :scope, :privacy, :subject, :predicate, :object,
                         :value, :narrative, :occurred, :recorded, :valid_from, NULL,
                         :source, :confidence, :strength, :version, 'active',
                         :decay_profile, :extra)
                    """
                ),
                {
                    "id": item_id,
                    "type": candidate.type,
                    "scope": candidate.scope,
                    "privacy": candidate.privacy,
                    "subject": subject,
                    "predicate": predicate,
                    "object": object_value,
                    "value": value,
                    "narrative": candidate.narrative,
                    "occurred": occurred,
                    "recorded": now,
                    "valid_from": occurred,
                    "source": candidate.source,
                    "confidence": candidate.confidence,
                    "strength": candidate.strength,
                    "version": version,
                    "decay_profile": candidate.decay_profile,
                    "extra": json.dumps(extra_payload, ensure_ascii=False),
                },
            )
            if vector:
                await conn.execute(
                    text(
                        "INSERT OR REPLACE INTO memory_embeddings "
                        "(item_id, model, vector) VALUES (:item_id, :model, :vector)"
                    ),
                    {
                        "item_id": item_id,
                        "model": model_name,
                        "vector": json.dumps(vector),
                    },
                )
            await conn.execute(
                text(
                    """
                    INSERT OR IGNORE INTO memory_versions
                        (item_id, version, snapshot, created_at, reason)
                    VALUES (:item_id, :version, :snapshot, :created_at, :reason)
                    """
                ),
                {
                    "item_id": item_id,
                    "version": version,
                    "snapshot": json.dumps(
                        {
                            "id": item_id,
                            "type": candidate.type,
                            "scope": candidate.scope,
                            "subject": subject,
                            "predicate": predicate,
                            "object": object_value,
                            "value": value,
                            "narrative": candidate.narrative,
                        },
                        ensure_ascii=False,
                    ),
                    "created_at": now,
                    "reason": "created",
                },
            )
        return item_id

    @staticmethod
    def _scope_tags_from_item(item: dict[str, Any]) -> MemoryScope:
        extra = item.get("extra")
        if isinstance(extra, str):
            try:
                payload = json.loads(extra)
            except ValueError:
                payload = {}
        elif isinstance(extra, dict):
            payload = extra
        else:
            payload = {}
        tags = payload.get("scope_tags") if isinstance(payload, dict) else None
        if isinstance(tags, dict):
            return MemoryScope(
                owner=str(tags.get("owner") or "user"),
                subject=str(tags.get("subject") or "user"),
                audience=tuple(
                    str(entry) for entry in tags.get("audience") or ("private",)
                ),
                context=str(tags.get("context") or "private"),
                relation=str(tags.get("relation") or "familiar"),
                sensitivity=str(tags.get("sensitivity") or "normal"),
                inference=str(tags.get("inference") or "direct"),
                retention=str(tags.get("retention") or "long"),
                role=str(tags.get("role") or "friend"),
                device=str(tags.get("device") or "desktop"),
            )
        return scope_from_short(str(item.get("scope") or "private"))

    async def search(
        self, query: MemoryQuery, query_vector: list[float] | None = None
    ) -> list[dict[str, Any]]:
        conditions = ["state = 'active'"]
        params: dict[str, Any] = {}
        if query.scope is not None:
            conditions.append("scope = :scope")
            params["scope"] = query.scope
        placeholders = []
        for index, privacy in enumerate(query.privacy_allow):
            key = f"privacy_{index}"
            placeholders.append(f":{key}")
            params[key] = privacy
        if placeholders:
            conditions.append(f"privacy IN ({', '.join(placeholders)})")
        since, until = query.time_range
        if since is not None:
            conditions.append("COALESCE(occurred_at, recorded_at) >= :since")
            params["since"] = since.isoformat()
        if until is not None:
            conditions.append("COALESCE(occurred_at, recorded_at) <= :until")
            params["until"] = until.isoformat()
        sql = "SELECT * FROM memory_items WHERE " + " AND ".join(conditions)
        async with self._engine.connect() as conn:
            rows = (await conn.execute(text(sql), params)).mappings().all()
        query_tokens = _tokens(query.text)
        suppression_map = await self.suppression_topics()
        vectors: dict[str, list[float]] = {}
        if query_vector is not None:
            async with self._engine.connect() as conn:
                vector_rows = (
                    await conn.execute(
                        text("SELECT item_id, vector FROM memory_embeddings")
                    )
                ).all()
            vectors = {str(row[0]): json.loads(str(row[1])) for row in vector_rows}
        scored: list[tuple[float, dict[str, Any], tuple[str, ...]]] = []
        for row in rows:
            item = dict(row)
            haystack = " ".join(
                str(item.get(key) or "")
                for key in ("narrative", "subject", "predicate", "object", "value")
            )
            if any(
                topic and topic in haystack
                for topic in suppression_map.get(str(item.get("scope")), ())
            ):
                continue
            item_tokens = _tokens(haystack)
            overlap = (
                len(query_tokens & item_tokens) / max(1, len(query_tokens))
                if query_tokens
                else 0.0
            )
            needle = query.text.strip()
            exact = bool(needle) and needle in haystack
            if query.entities:
                entity_text = " ".join(query.entities)
                if entity_text not in haystack:
                    continue
                lexical = True
            elif exact:
                lexical = True
            else:
                # 直接对原文算中文二元组。`_tokens` 已经含单字与二元组，再在它上面
                # 取「二元组」会得到二元组的二元组：查询「食物0」与「用户喜欢食物19」
                # 于是也能凑出三条共同项，50 条事实时每个查询都返回满预算。
                lexical = bigram_overlap(needle, haystack)
            vector = vectors.get(str(item.get("id")))
            cosine = (
                _cosine(query_vector, vector)
                if query_vector is not None and vector is not None
                else 0.0
            )
            # 成为候选要字面相关，向量只做次序微调：这个 provider 的余弦对任意
            # 两段中文都落在 0.43–0.47（2026-11-21 用 7 条已存向量对「在吗/哦」
            # 实测），拿它当门槛等于不设门槛，一条「伴侣不在家时…」的泛化对
            # 「哦」也有 0.458，于是每一轮都进提示词。等相似度分布量出来之前，
            # 语义召回不越过字面证据自己放行。
            if not lexical:
                continue
            relevance = max(overlap, 0.5) if exact else overlap
            if relevance <= 0.0:
                continue
            strength = min(float(item.get("strength") or 1.0), 2.0) / 2.0
            half_life = _half_life(str(item.get("decay_profile") or "default"))
            recency = math.pow(0.5, _age_days(item.get("occurred_at")) / half_life)
            # 置信度是乘数，不是第四个加数：一条 0.5 的条目和一条 1.0 的条目
            # 文本重合相同时，后者必须排在前面；置信度 1.0 的条目分数一点不变。
            confidence = float(item.get("confidence") or 1.0)
            if not 0.0 <= confidence <= 1.0:
                confidence = 1.0
            score = (
                relevance
                * (0.6 + 0.4 * strength)
                * (0.5 + 0.5 * confidence)
                * (0.5 + 0.5 * recency)
            )
            reasons: list[str] = []
            if overlap > 0 or exact:
                reasons.append("text")
            if query.entities:
                reasons.append("entity")
            if query_vector is not None and cosine > 0.0:
                score += 0.02 * cosine
                reasons.append("vector")
            reasons.append("strength")
            reasons.append("recency")
            if confidence < 1.0:
                reasons.append("confidence")
            extra = item.get("extra")
            if query.emotion and isinstance(extra, str) and query.emotion in extra:
                score += 0.1
                reasons.append("emotion")
            if query.access is not None:
                decision = self._access.decide(
                    self._scope_tags_from_item(item), query.access
                )
                if decision.decision in {"deny", "ignorance"}:
                    continue
                item["narrative"] = self._projection.render(
                    decision, str(item.get("narrative") or "")
                )
            scored.append((score, item, tuple(reasons)))
        scored.sort(key=lambda entry: entry[0], reverse=True)
        rows_out = [
            {"item": item, "score": score, "reasons": reasons}
            for score, item, reasons in scored
        ]
        ranked = rerank(rows_out, classify_intent(query.text))
        return mmr(ranked, budget=max(1, query.budget))

    async def forget(self, request: ForgetRequest) -> int:
        conditions = ["1 = 1"]
        params: dict[str, Any] = {}
        if request.ids:
            placeholders = []
            for index, item_id in enumerate(request.ids):
                key = f"id_{index}"
                placeholders.append(f":{key}")
                params[key] = item_id
            conditions.append(f"id IN ({', '.join(placeholders)})")
        if request.scope is not None:
            conditions.append("scope = :scope")
            params["scope"] = request.scope
        since, until = request.time_range
        if since is not None:
            conditions.append("COALESCE(occurred_at, recorded_at) >= :since")
            params["since"] = since.isoformat()
        if until is not None:
            conditions.append("COALESCE(occurred_at, recorded_at) <= :until")
            params["until"] = until.isoformat()
        if request.entity:
            conditions.append(
                "(subject LIKE :entity OR object LIKE :entity OR narrative LIKE :entity)"
            )
            params["entity"] = f"%{request.entity}%"
        where = " AND ".join(conditions)
        async with self._engine.begin() as conn:
            if request.hard:
                ids = [
                    row[0]
                    for row in (
                        await conn.execute(
                            text(f"SELECT id FROM memory_items WHERE {where}"), params
                        )
                    ).all()
                ]
                await conn.execute(
                    text(f"DELETE FROM memory_items WHERE {where}"), params
                )
                for item_id in ids:
                    await conn.execute(
                        text("DELETE FROM memory_versions WHERE item_id = :id"),
                        {"id": item_id},
                    )
                    await conn.execute(
                        text("DELETE FROM memory_embeddings WHERE item_id = :id"),
                        {"id": item_id},
                    )
                return len(ids)
            result = await conn.execute(
                text(
                    f"UPDATE memory_items SET state = 'forgotten', "
                    f"valid_to = :now WHERE {where}"
                ),
                {**params, "now": _utc_now()},
            )
            return int(result.rowcount or 0)

    async def decay(self, now) -> dict[str, int]:
        async with self._engine.begin() as conn:
            rows = (
                await conn.execute(
                    text("SELECT * FROM memory_items WHERE state = 'active'")
                )
            ).mappings().all()
            updates = plan_decay([dict(row) for row in rows], now)
            if updates:
                await conn.execute(
                    text(
                        "UPDATE memory_items SET strength = :strength, "
                        "state = :state WHERE id = :id"
                    ),
                    [
                        {
                            "strength": update.strength,
                            "state": update.state,
                            "id": update.id,
                        }
                        for update in updates
                    ],
                )
        return {
            "updated": len(updates),
            "archived": sum(1 for item in updates if item.state == "archived"),
        }

    async def stats(self) -> MemoryStats:
        async with self._engine.connect() as conn:
            items = int(
                (
                    await conn.execute(
                        text("SELECT COUNT(*) FROM memory_items WHERE state = 'active'")
                    )
                ).scalar_one()
            )
            events = int(
                (await conn.execute(text("SELECT COUNT(*) FROM memory_events"))).scalar_one()
            )
            forgotten = int(
                (
                    await conn.execute(
                        text("SELECT COUNT(*) FROM memory_items WHERE state = 'forgotten'")
                    )
                ).scalar_one()
            )
            traces = int(
                (await conn.execute(text("SELECT COUNT(*) FROM memory_traces"))).scalar_one()
            )
            active_rows = (
                await conn.execute(
                    text(
                        "SELECT scope, type, state FROM memory_items "
                        "WHERE state = 'active'"
                    )
                )
            ).mappings().all()
            audit_report = audit_stats([dict(row) for row in active_rows], [])
            by_scope = audit_report["by_scope"]
            by_type = audit_report["by_type"]
        await record_quality(
            self,
            {
                "items": float(items),
                "events": float(events),
                "forgotten": float(forgotten),
            },
        )
        return MemoryStats(
            items=items,
            events=events,
            by_scope=by_scope,
            by_type=by_type,
            forgotten=forgotten,
            traces=traces,
        )

    async def add_suppression(self, topic: str, scope: str) -> str:
        suppression_id = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO memory_suppressions "
                    "(id, topic, scope, created_at) "
                    "VALUES (:id, :topic, :scope, :ts)"
                ),
                {
                    "id": suppression_id,
                    "topic": topic,
                    "scope": scope,
                    "ts": _utc_now(),
                },
            )
        return suppression_id

    async def list_suppressions(self) -> list[dict[str, str]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT id, topic, scope FROM memory_suppressions "
                        "ORDER BY created_at"
                    )
                )
            ).mappings().all()
        return [dict(row) for row in rows]

    async def clear_suppression(self, suppression_id: str) -> bool:
        async with self._engine.begin() as conn:
            result = await conn.execute(
                text("DELETE FROM memory_suppressions WHERE id = :id"),
                {"id": suppression_id},
            )
        return bool(result.rowcount)

    async def suppression_topics(self) -> dict[str, list[str]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text("SELECT topic, scope FROM memory_suppressions")
                )
            ).all()
        result: dict[str, list[str]] = {}
        for topic, scope in rows:
            result.setdefault(str(scope), []).append(str(topic))
        return result

    async def reinforce(self, item_ids: list[str]) -> int:
        if not item_ids:
            return 0
        async with self._engine.begin() as conn:
            result = await conn.execute(
                text(
                    "UPDATE memory_items SET "
                    "strength = MIN(2.0, strength + 0.05), "
                    "confidence = MIN(1.0, confidence + 0.02) "
                    "WHERE id IN :ids"
                ).bindparams(bindparam("ids", expanding=True)),
                {"ids": item_ids},
            )
        return int(result.rowcount or 0)

    async def record_trace(self, query: MemoryQuery, hits: list[dict[str, Any]]) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO memory_traces (id, query, hits, created_at)
                    VALUES (:id, :query, :hits, :created_at)
                    """
                ),
                {
                    "id": str(uuid.uuid4()),
                    "query": json.dumps(
                        {
                            "text": query.text,
                            "scope": query.scope,
                            "budget": query.budget,
                        },
                        ensure_ascii=False,
                    ),
                    "hits": json.dumps(hits, ensure_ascii=False, default=str),
                    "created_at": _utc_now(),
                },
            )

    async def unconsolidated_scopes(self) -> list[str]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT DISTINCT scope FROM memory_events "
                        "WHERE consolidated = 0 ORDER BY scope"
                    )
                )
            ).all()
        return [str(row[0]) for row in rows]

    async def unconsolidated_events(self, scope: str) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT * FROM memory_events
                        WHERE scope = :scope AND consolidated = 0
                        ORDER BY occurred_at, rowid
                        """
                    ),
                    {"scope": scope},
                )
            ).mappings().all()
        return [dict(row) for row in rows]

    async def mark_consolidated(self, event_ids: list[str]) -> None:
        if not event_ids:
            return
        async with self._engine.begin() as conn:
            for event_id in event_ids:
                await conn.execute(
                    text("UPDATE memory_events SET consolidated = 1 WHERE id = :id"),
                    {"id": event_id},
                )
            await conn.execute(
                text(
                    "UPDATE memory_consolidation_queue "
                    "SET status = 'done', updated_at = :ts "
                    "WHERE event_id = :event_id"
                ),
                [{"event_id": event_id, "ts": _utc_now()} for event_id in event_ids],
            )
