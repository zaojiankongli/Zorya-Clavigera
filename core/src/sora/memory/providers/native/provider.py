from __future__ import annotations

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
from sora.store.db import ensure_memory_scope_map


class NativeMemoryProvider:
    def __init__(self, engine: AsyncEngine, clock=None) -> None:
        self._engine = engine
        self._cognition = CognitionStore(engine)
        self._episodes = EpisodeStore(engine)
        self._clock = clock

    async def open(self) -> None:
        async with self._engine.begin() as conn:
            await ensure_memory_scope_map(conn)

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
            await self._write_scope(item_id, candidate.scope, candidate.privacy)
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
        await self._write_scope(assertion.id, candidate.scope, candidate.privacy)
        return assertion.id

    async def recall(self, query: MemoryQuery) -> MemoryResult:
        assertions = await self._cognition.list_active_assertions(limit=10000)
        text = query.text.strip()
        if text:
            assertions = [
                assertion for assertion in assertions if text in assertion.display()
            ]
        scope_map = await self._load_scope([assertion.id for assertion in assertions])
        hits: list[MemoryHit] = []
        for rank, assertion in enumerate(assertions):
            scope, privacy = scope_map.get(assertion.id, ("private", "private"))
            if query.scope is not None and query.scope != scope:
                continue
            if privacy not in query.privacy_allow:
                continue
            hits.append(
                MemoryHit(
                    item={
                        "id": assertion.id,
                        "type": "fact",
                        "scope": scope,
                        "privacy": privacy,
                        "narrative": assertion.display(),
                        "source": assertion.source_evidence_id or "",
                    },
                    score=1.0 / (rank + 1),
                    reasons=("semantic",),
                    source=assertion.source_evidence_id or "",
                )
            )
        episodes = await self._episodes.list_open(limit=1000)
        episode_map = await self._load_scope(
            [str(episode["episode_id"]) for episode in episodes]
        )
        for episode in episodes:
            title = str(episode.get("title") or "")
            summary = str(episode.get("subjective_summary") or "")
            if text and text not in title and text not in summary:
                continue
            item_id = str(episode["episode_id"])
            scope, privacy = episode_map.get(item_id, ("private", "private"))
            if query.scope is not None and query.scope != scope:
                continue
            if privacy not in query.privacy_allow:
                continue
            hits.append(
                MemoryHit(
                    item={
                        "id": item_id,
                        "type": "episode",
                        "scope": scope,
                        "privacy": privacy,
                        "narrative": summary or title,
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
            truncated=len(assertions) >= max(1, query.budget),
            trace={},
        )

    async def forget(self, request: ForgetRequest) -> ForgetResult:
        removed = 0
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
            except ValueError:
                continue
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

    async def _write_scope(self, item_id: str, scope: str, privacy: str) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT OR REPLACE INTO memory_scope_map
                        (item_id, scope, privacy, created_at)
                    VALUES (:item_id, :scope, :privacy, :created_at)
                    """
                ),
                {
                    "item_id": item_id,
                    "scope": scope,
                    "privacy": privacy,
                    "created_at": datetime.now().astimezone().isoformat(),
                },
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
