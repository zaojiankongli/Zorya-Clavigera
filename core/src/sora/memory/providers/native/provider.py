from __future__ import annotations

import json
from datetime import datetime
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.episode import EpisodeStore
from sora.cognition.store import CognitionStore
from sora.memory.contract import (
    ConsolidateReport,
    ForgetRequest,
    ForgetResult,
    MemoryCandidate,
    MemoryEvent,
    MemoryHit,
    MemoryQuery,
    MemoryResult,
    MemoryStats,
)
from sora.memory.scope import (
    AccessEngine,
    MemoryScope,
    Projection,
    scope_from_short,
)
from sora.memory.text import bigram_overlap
from sora.store.db import ensure_memory_scope_map, ensure_native_memory_suppressions


def _suppressed(
    haystack: str, scope: str, suppressions: dict[str, list[str]]
) -> bool:
    return any(
        topic and topic in haystack for topic in suppressions.get(scope, ())
    )


def _matches(needle: str, haystack: str) -> bool:
    if not needle:
        return True
    if needle in haystack:
        return True
    return bigram_overlap(needle, haystack)


class NativeMemoryProvider:
    def __init__(self, engine: AsyncEngine, clock=None) -> None:
        self._engine = engine
        self._cognition = CognitionStore(engine)
        self._episodes = EpisodeStore(engine)
        self._clock = clock
        self._access = AccessEngine()
        self._projection = Projection()

    async def open(self) -> None:
        async with self._engine.begin() as conn:
            await ensure_memory_scope_map(conn)
            await ensure_native_memory_suppressions(conn)

    async def close(self) -> None:
        return None

    async def observe(self, event: MemoryEvent) -> str:
        content = str(
            event.payload.get("text") or event.payload.get("content") or ""
        ).strip()
        if not content:
            raise ValueError("event has no text content")
        return await self._cognition.append_evidence(
            content=content,
            source=event.source,
            kind=event.kind,
            occurred_at=(
                event.occurred_at.isoformat()
                if event.occurred_at is not None
                else None
            ),
            message_id=event.event_id,
        )

    async def remember(self, candidate: MemoryCandidate) -> str | None:
        if candidate.type == "episode":
            item_id = str(uuid4())
            async with self._engine.begin() as conn:
                await conn.execute(
                    text(
                        """
                        INSERT INTO episodes
                            (id, title, summary, conversation_id, started_at,
                             status, participants_json, activity_id,
                             subjective_summary, closure_state)
                        VALUES
                            (:id, :title, '', NULL, :ts, 'active', '[]', NULL,
                             :summary, 'open')
                        """
                    ),
                    {
                        "id": item_id,
                        "title": candidate.narrative[:60],
                        "ts": datetime.now().astimezone().isoformat(),
                        "summary": candidate.narrative,
                    },
                )
            await self._write_scope(
                item_id, candidate.scope, candidate.privacy, candidate.scope_tags
            )
            return item_id
        if candidate.type not in {
            "fact",
            "relationship",
            "plan",
            "self",
            "emotion",
            "skill",
        }:
            return None
        claim = candidate.claim
        assertion = await self._cognition.upsert_assertion(
            subject=claim.get("subject", ""),
            predicate=claim.get("predicate", ""),
            object=claim.get("value") or claim.get("object", ""),
            source_evidence_id=candidate.source or None,
            confidence=candidate.confidence,
        )
        if assertion is None:
            return None
        await self._write_scope(
            assertion.id, candidate.scope, candidate.privacy, candidate.scope_tags
        )
        return assertion.id

    async def recall(self, query: MemoryQuery) -> MemoryResult:
        needle = query.text.strip()
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT a.id, a.subject, a.predicate, a.object, "
                        "a.source_evidence_id, m.scope, m.privacy, "
                        "m.owner, m.subject AS scope_subject, m.audience_json, "
                        "m.context, m.relation, m.sensitivity, m.inference, "
                        "m.retention, m.role, m.device "
                        "FROM assertions a "
                        "LEFT JOIN memory_scope_map m ON m.item_id = a.id "
                        "WHERE a.status = 'active' "
                        "ORDER BY a.updated_at DESC LIMIT 10000"
                    )
                )
            ).mappings().all()
            episode_rows = (
                await conn.execute(
                    text(
                        "SELECT e.id, e.title, e.subjective_summary, "
                        "m.scope, m.privacy, "
                        "m.owner, m.subject AS scope_subject, m.audience_json, "
                        "m.context, m.relation, m.sensitivity, m.inference, "
                        "m.retention, m.role, m.device "
                        "FROM episodes e "
                        "LEFT JOIN memory_scope_map m ON m.item_id = e.id "
                        "WHERE e.status = 'active' "
                        "AND e.closure_state = 'open' "
                        "ORDER BY e.started_at DESC LIMIT 1000"
                    )
                )
            ).mappings().all()
        suppressions = await self._suppression_topics()
        hits: list[MemoryHit] = []
        for rank, row in enumerate(rows):
            display = f"{row['subject']}:{row['predicate']}={row['object']}"
            if not _matches(needle, display):
                continue
            if _suppressed(display, str(row["scope"] or "private"), suppressions):
                continue
            scope = str(row["scope"] or "private")
            privacy = str(row["privacy"] or "private")
            if query.scope is not None and query.scope != scope:
                continue
            if privacy not in query.privacy_allow:
                continue
            narrative = display
            if query.access is not None:
                decision = self._access.decide(
                    self._scope_from_row(row), query.access
                )
                if decision.decision in {"deny", "ignorance"}:
                    continue
                narrative = self._projection.render(decision, narrative)
            hits.append(
                MemoryHit(
                    item={
                        "id": row["id"],
                        "type": "fact",
                        "scope": scope,
                        "privacy": privacy,
                        "narrative": narrative,
                        "source": row["source_evidence_id"] or "",
                    },
                    score=1.0 / (rank + 1),
                    reasons=("semantic",),
                    source=row["source_evidence_id"] or "",
                )
            )
        for row in episode_rows:
            title = str(row["title"] or "")
            summary = str(row["subjective_summary"] or "")
            if not _matches(needle, title) and not _matches(needle, summary):
                continue
            scope = str(row["scope"] or "private")
            privacy = str(row["privacy"] or "private")
            if query.scope is not None and query.scope != scope:
                continue
            if privacy not in query.privacy_allow:
                continue
            if _suppressed(
                summary or title, scope, suppressions
            ):
                continue
            narrative = summary or title
            if query.access is not None:
                decision = self._access.decide(
                    self._scope_from_row(row), query.access
                )
                if decision.decision in {"deny", "ignorance"}:
                    continue
                narrative = self._projection.render(decision, narrative)
            hits.append(
                MemoryHit(
                    item={
                        "id": row["id"],
                        "type": "episode",
                        "scope": scope,
                        "privacy": privacy,
                        "narrative": narrative,
                        "source": "",
                    },
                    score=0.5,
                    reasons=("episode",),
                    source="",
                )
            )
        hits = hits[: max(1, query.budget)]
        return MemoryResult(
            hits=tuple(hits),
            truncated=len(rows) >= max(1, query.budget),
            trace={},
        )

    async def suppression_topics(self) -> dict[str, list[str]]:
        return await self._suppression_topics()

    async def clear_suppression(self, suppression_id: str) -> bool:
        async with self._engine.begin() as conn:
            result = await conn.execute(
                text("DELETE FROM native_memory_suppressions WHERE id = :id"),
                {"id": suppression_id},
            )
        return bool(result.rowcount)

    async def list_suppressions(self) -> list[dict[str, str]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT id, topic, scope FROM native_memory_suppressions "
                        "ORDER BY created_at"
                    )
                )
            ).mappings().all()
        return [dict(row) for row in rows]

    async def _suppression_topics(self) -> dict[str, list[str]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text("SELECT topic, scope FROM native_memory_suppressions")
                )
            ).all()
        result: dict[str, list[str]] = {}
        for topic, scope in rows:
            result.setdefault(str(scope), []).append(str(topic))
        return result

    async def forget(self, request: ForgetRequest) -> ForgetResult:
        if request.suppress:
            topic = (request.topic or "").strip()
            if not topic:
                raise ValueError("suppress forget requires a topic")
            async with self._engine.begin() as conn:
                await conn.execute(
                    text(
                        "INSERT INTO native_memory_suppressions "
                        "(id, topic, scope, created_at) "
                        "VALUES (:id, :topic, :scope, :ts)"
                    ),
                    {
                        "id": str(uuid4()),
                        "topic": topic,
                        "scope": request.scope or "private",
                        "ts": datetime.now().astimezone().isoformat(),
                    },
                )
            return ForgetResult(removed=0, mode="suppress")
        removed = 0
        if not request.ids and request.scope is None and request.entity is None:
            raise ValueError(
                "forget requires ids, a scope or an entity; a bare request would"
                " delete every active assertion"
            )
        if request.ids:
            for item_id in request.ids:
                if await self._cognition.forget_assertion(item_id):
                    await self._delete_scope(item_id)
                    removed += 1
            return ForgetResult(removed=removed, mode="soft")
        assertions = await self._cognition.list_active_assertions(limit=10000)
        scope_map = await self._load_scope([assertion.id for assertion in assertions])
        for assertion in assertions:
            scope, _privacy = scope_map.get(assertion.id, ("private", "private"))
            if request.scope is not None and request.scope != scope:
                continue
            if await self._cognition.forget_assertion(assertion.id):
                await self._delete_scope(assertion.id)
                removed += 1
        return ForgetResult(removed=removed, mode="soft")

    async def consolidate(self, scope: str, now: datetime) -> ConsolidateReport:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT id, content, recorded_at FROM evidence_events "
                        "ORDER BY recorded_at DESC LIMIT 50"
                    )
                )
            ).mappings().all()
        if not rows:
            return ConsolidateReport(episodes_created=0, items_updated=0, skipped=0)
        latest = str(rows[0]["recorded_at"])
        async with self._engine.connect() as conn:
            existing = (
                await conn.execute(
                    text(
                        "SELECT started_at FROM episodes "
                        "WHERE status = 'active' ORDER BY started_at DESC LIMIT 1"
                    )
                )
            ).scalar()
        if existing is not None and str(existing) >= latest:
            return ConsolidateReport(
                episodes_created=0, items_updated=0, skipped=len(rows)
            )
        texts = [str(row["content"]) for row in reversed(rows)]
        summary = " / ".join(texts)[:2000]
        item_id = str(uuid4())
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO episodes
                        (id, title, summary, conversation_id, started_at, status,
                         participants_json, activity_id, subjective_summary,
                         closure_state)
                    VALUES
                        (:id, :title, '', NULL, :ts, 'active', '[]', NULL,
                         :summary, 'open')
                    """
                ),
                {
                    "id": item_id,
                    "title": texts[0][:60],
                    "ts": datetime.now().astimezone().isoformat(),
                    "summary": summary,
                },
            )
        await self._write_scope(item_id, scope, "private")
        return ConsolidateReport(episodes_created=1, items_updated=0, skipped=0)

    async def decay(self, now: datetime) -> dict[str, int]:
        from sora.memory.forget import retention_days

        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT m.item_id, m.privacy, "
                        "COALESCE(e.occurred_at, m.created_at) AS seen_at "
                        "FROM memory_scope_map m "
                        "LEFT JOIN assertions a ON a.id = m.item_id "
                        "LEFT JOIN evidence_events e "
                        "ON e.id = a.source_evidence_id"
                    )
                )
            ).mappings().all()
        removed = 0
        for row in rows:
            try:
                created = datetime.fromisoformat(str(row["seen_at"]))
            except ValueError as exc:
                raise ValueError(
                    f"invalid seen_at for {row['item_id']}: {row['seen_at']!r}"
                ) from exc
            age_days = max(
                0.0, (now - created).total_seconds() / 86400.0
            )
            if age_days < retention_days(str(row["privacy"])):
                continue
            item_id = str(row["item_id"])
            if await self._cognition.forget_assertion(item_id):
                async with self._engine.begin() as conn:
                    await conn.execute(
                        text("DELETE FROM memory_scope_map WHERE item_id = :id"),
                        {"id": item_id},
                    )
                removed += 1
        return {"updated": removed, "archived": removed}

    async def stats(self) -> MemoryStats:
        assertions = await self._cognition.list_active_assertions(limit=10000)
        scope_map = await self._load_scope([assertion.id for assertion in assertions])
        by_scope: dict[str, int] = {}
        for assertion in assertions:
            scope, _privacy = scope_map.get(assertion.id, ("private", "private"))
            by_scope[scope] = by_scope.get(scope, 0) + 1
        return MemoryStats(
            items=len(assertions),
            events=0,
            by_scope=by_scope,
            by_type={"fact": len(assertions)} if assertions else {},
            forgotten=0,
            traces=0,
        )

    async def health(self) -> bool:
        try:
            await self._cognition.list_active_assertions(limit=1)
        except Exception:  # noqa: BLE001 - health probe reports connectivity only
            return False
        return True

    async def _write_scope(
        self,
        item_id: str,
        scope: str,
        privacy: str,
        tags: MemoryScope | None = None,
    ) -> None:
        memory_scope = tags if tags is not None else scope_from_short(scope)
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT OR REPLACE INTO memory_scope_map
                        (item_id, scope, privacy, created_at, owner, subject,
                         audience_json, context, relation, sensitivity,
                         inference, retention, role, device)
                    VALUES
                        (:item_id, :scope, :privacy, :created_at, :owner,
                         :subject, :audience_json, :context, :relation,
                         :sensitivity, :inference, :retention, :role, :device)
                    """
                ),
                {
                    "item_id": item_id,
                    "scope": scope,
                    "privacy": privacy,
                    "created_at": datetime.now().astimezone().isoformat(),
                    "owner": memory_scope.owner,
                    "subject": memory_scope.subject,
                    "audience_json": json.dumps(
                        list(memory_scope.audience), ensure_ascii=False
                    ),
                    "context": memory_scope.context,
                    "relation": memory_scope.relation,
                    "sensitivity": memory_scope.sensitivity,
                    "inference": memory_scope.inference,
                    "retention": memory_scope.retention,
                    "role": memory_scope.role,
                    "device": memory_scope.device,
                },
            )

    @staticmethod
    def _scope_from_row(row) -> MemoryScope:  # type: ignore[no-untyped-def]
        raw_audience = str(row["audience_json"] or "[]")
        try:
            audience = tuple(json.loads(raw_audience))
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"invalid audience_json for {row.get('item_id') or row.get('id')}: "
                f"{raw_audience!r}"
            ) from exc
        if not audience:
            audience = ("private",)
        return MemoryScope(
            owner=str(row["owner"] or "user"),
            subject=str(row["scope_subject"] or "user"),
            audience=audience,
            context=str(row["context"] or "private"),
            relation=str(row["relation"] or "familiar"),
            sensitivity=str(row["sensitivity"] or "normal"),
            inference=str(row["inference"] or "direct"),
            retention=str(row["retention"] or "long"),
            role=str(row["role"] or "friend"),
            device=str(row["device"] or "desktop"),
        )

    async def _load_scope(self, item_ids: list[str]) -> dict[str, tuple[str, str]]:
        if not item_ids:
            return {}
        placeholders = ", ".join(f":id_{index}" for index in range(len(item_ids)))
        params = {f"id_{index}": item_id for index, item_id in enumerate(item_ids)}
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        f"SELECT item_id, scope, privacy FROM memory_scope_map "
                        f"WHERE item_id IN ({placeholders})"
                    ),
                    params,
                )
            ).all()
        return {
            str(row[0]): (str(row[1]), str(row[2])) for row in rows
        }

    async def _delete_scope(self, item_id: str) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM memory_scope_map WHERE item_id = :item_id"),
                {"item_id": item_id},
            )
