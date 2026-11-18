from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from sora.memory.contract import (
    MEMORY_PRIVACY,
    MEMORY_SCOPES,
    MEMORY_TYPES,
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
from sora.memory.narrative import build_narrative
from sora.memory.providers.independent.store import IndependentMemoryStore
from sora.memory.social import person_from_candidate


class IndependentMemoryProvider:
    def __init__(self, db_path: str | Path, *, clock=None, embedding=None) -> None:
        self._db_path = Path(db_path)
        self._clock = clock
        self._embedding = embedding
        self._engine: AsyncEngine | None = None
        self._store: IndependentMemoryStore | None = None

    async def open(self) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._engine = create_async_engine(f"sqlite+aiosqlite:///{self._db_path}")
        self._store = IndependentMemoryStore(self._engine)
        await self._store.ensure_schema()

    async def close(self) -> None:
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None
            self._store = None

    def _require(self) -> IndependentMemoryStore:
        if self._store is None:
            raise RuntimeError("independent memory provider is not open")
        return self._store

    async def observe(self, event: MemoryEvent) -> str:
        return await self._require().add_event(event)

    async def remember(self, candidate: MemoryCandidate) -> str | None:
        from sora.memory.salience import SalienceFactors, bucket, score

        self._validate(candidate)
        factors = SalienceFactors(
            user_emphasis=1.0,
            arousal=1.0 if candidate.type == "emotion" else 0.0,
            relationship=1.0 if candidate.type == "relationship" else 0.0,
            commitment=1.0 if candidate.type == "plan" else 0.0,
        )
        if bucket(score(factors)) == "drop":
            return None
        vector = None
        model_name = ""
        if self._embedding is not None:
            vector = await self._embedding.embed(candidate.narrative)
            settings = getattr(self._embedding, "_settings", {})
            model_name = str(settings.get("model") or type(self._embedding).__name__)
        short_id = await self._require().add_short_term(candidate)
        item_id = await self._require().upsert_item(
            candidate, vector=vector, model_name=model_name
        )
        if item_id is not None:
            await self._require().delete_short_term(short_id)
        person = person_from_candidate(candidate)
        if item_id is not None and person is not None:
            await self._require().remember_person(
                name=person.name,
                relation=person.relation,
                scope=person.scope,
                notes=person.notes,
            )
        return item_id

    async def recall(self, query: MemoryQuery) -> MemoryResult:
        query_vector = None
        if self._embedding is not None and query.text.strip():
            query_vector = await self._embedding.embed(query.text)
        rows = await self._require().search(query, query_vector=query_vector)
        hits = tuple(
            MemoryHit(
                item=row["item"],
                score=float(row["score"]),
                reasons=tuple(row["reasons"]),
                source=str(row["item"].get("source") or ""),
            )
            for row in rows
        )
        result = MemoryResult(
            hits=hits,
            truncated=len(rows) >= max(1, query.budget),
            trace={"count": len(rows)},
        )
        await self._require().record_trace(
            query, [{"id": hit.item["id"], "score": hit.score} for hit in hits]
        )
        return result

    async def forget(self, request: ForgetRequest) -> ForgetResult:
        removed = await self._require().forget(request)
        return ForgetResult(removed=removed, mode="hard" if request.hard else "soft")

    async def consolidate(self, scope: str, now: datetime) -> ConsolidateReport:
        events = await self._require().unconsolidated_events(scope)
        if not events:
            return ConsolidateReport(episodes_created=0, items_updated=0, skipped=0)
        texts: list[str] = []
        event_ids: list[str] = []
        for event in events:
            event_ids.append(str(event["id"]))
            try:
                payload = json.loads(str(event.get("payload") or "{}"))
            except json.JSONDecodeError:
                payload = {}
            text = str(payload.get("text") or payload.get("content") or "").strip()
            if text:
                texts.append(text)
        narrative = " / ".join(texts)[:2000] or "未命名情节"
        candidate = MemoryCandidate(
            type="episode",
            scope=scope,
            privacy="private",
            claim={
                "subject": scope,
                "predicate": "episode",
                "object": narrative[:200],
                "value": narrative[:200],
            },
            narrative=narrative,
            occurred_at=now,
            source=",".join(event_ids),
            confidence=0.8,
            strength=1.0,
            decay_profile="episode",
            extra={"event_count": len(events)},
        )
        record = build_narrative(scope, texts, event_ids)
        item_id = await self._require().upsert_item(candidate)
        await self._require().record_narrative(
            record.theme, record.summary, list(record.item_ids)
        )
        await self._require().mark_consolidated(event_ids)
        return ConsolidateReport(
            episodes_created=1 if item_id else 0,
            items_updated=0,
            skipped=0,
        )

    async def decay(self, now: datetime) -> dict[str, int]:
        result = await self._require().decay(now)
        result["expired_short_term"] = await self._require().expire_short_term(now)
        return result

    async def stats(self) -> MemoryStats:
        return await self._require().stats()

    async def health(self) -> bool:
        try:
            await self._require().stats()
        except Exception:  # noqa: BLE001 - health probe reports connectivity only
            return False
        return True

    @staticmethod
    def _validate(candidate: MemoryCandidate) -> None:
        if candidate.type not in MEMORY_TYPES:
            raise ValueError(f"unknown memory type: {candidate.type}")
        if candidate.scope not in MEMORY_SCOPES and not candidate.scope.startswith(
            "group:"
        ):
            raise ValueError(f"unknown memory scope: {candidate.scope}")
        if candidate.privacy not in MEMORY_PRIVACY:
            raise ValueError(f"unknown memory privacy: {candidate.privacy}")
        if not 0.0 <= candidate.confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1")
        if not candidate.narrative.strip():
            raise ValueError("memory narrative must not be empty")