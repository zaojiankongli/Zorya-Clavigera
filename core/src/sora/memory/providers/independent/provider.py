from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from sora.continuity.vault import decrypt_aead, encrypt_aead
from sora.memory.consolidate import build_episode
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
from sora.memory.social import (
    participants_for_scope,
    person_from_candidate,
    speaker_from_candidate,
)


class IndependentMemoryProvider:
    def __init__(
        self,
        db_path: str | Path,
        *,
        clock=None,
        embedding=None,
        vault_key: bytes | None = None,
    ) -> None:
        self._db_path = Path(db_path)
        self._encrypted_path = Path(str(self._db_path) + ".enc")
        self._vault_key = vault_key
        self._clock = clock
        self._embedding = embedding
        self._engine: AsyncEngine | None = None
        self._store: IndependentMemoryStore | None = None

    async def open(self) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        if self._vault_key is not None and self._encrypted_path.exists():
            # 崩溃或被强制结束时磁盘上是「较新的明文 + 较旧的密文」，直接解密会把
            # 刚写入的记忆丢掉；只有密文确实更新时才用它替换工作副本。
            if (
                not self._db_path.exists()
                or self._encrypted_path.stat().st_mtime
                > self._db_path.stat().st_mtime
            ):
                self._db_path.write_bytes(
                    decrypt_aead(
                        self._vault_key,
                        self._encrypted_path.read_bytes(),
                        aad=b"memory-independent",
                    )
                )
        self._engine = create_async_engine(f"sqlite+aiosqlite:///{self._db_path}")
        self._store = IndependentMemoryStore(self._engine)
        await self._store.ensure_schema()

    async def close(self) -> None:
        if self._engine is not None:
            async with self._engine.connect() as conn:
                await conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
            await self._engine.dispose()
            self._engine = None
            self._store = None
        if self._vault_key is not None and self._db_path.exists():
            self._encrypted_path.write_bytes(
                encrypt_aead(
                    self._vault_key,
                    self._db_path.read_bytes(),
                    aad=b"memory-independent",
                )
            )
            for suffix in ("", "-wal", "-shm"):
                Path(str(self._db_path) + suffix).unlink(missing_ok=True)

    def _now(self) -> datetime:
        return self._clock() if self._clock is not None else datetime.now(UTC)

    def _require(self) -> IndependentMemoryStore:
        if self._store is None:
            raise RuntimeError("independent memory provider is not open")
        return self._store

    async def observe(self, event: MemoryEvent) -> str:
        return await self._require().add_event(event)

    async def remember(self, candidate: MemoryCandidate) -> str | None:
        from sora.memory.salience import (
            bucket,
            factors_from_candidate,
            load_weights,
            score,
        )

        self._validate(candidate)
        level = bucket(score(factors_from_candidate(candidate), load_weights()))
        if level == "drop":
            return None
        vector = None
        model_name = ""
        if self._embedding is not None:
            vector = await self._embedding.embed(candidate.narrative)
            settings = getattr(self._embedding, "_settings", {})
            model_name = str(settings.get("model") or type(self._embedding).__name__)
        short_id = (
            await self._require().add_short_term(candidate, now=self._now())
            if level == "buffer"
            else None
        )
        item_id = await self._require().upsert_item(
            candidate, vector=vector, model_name=model_name
        )
        if item_id is not None and short_id is not None:
            await self._require().delete_short_term(short_id)
        person = person_from_candidate(candidate)
        if item_id is not None and person is not None:
            await self._require().remember_person(
                name=person.name,
                relation=person.relation,
                scope=person.scope,
                notes=person.notes,
            )
        speaker = speaker_from_candidate(candidate)
        if item_id is not None and speaker is not None:
            await self._require().remember_person(
                name=speaker.name,
                relation=speaker.relation,
                scope=speaker.scope,
                notes=speaker.notes,
            )
        speaker = speaker_from_candidate(candidate)
        if item_id is not None and speaker is not None:
            await self._require().remember_person(
                name=speaker.name,
                relation=speaker.relation,
                scope=speaker.scope,
                notes=speaker.notes,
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
        await self._require().reinforce([str(hit.item["id"]) for hit in hits])
        return result

    async def forget(self, request: ForgetRequest) -> ForgetResult:
        if request.suppress:
            topic = (request.topic or "").strip()
            if not topic:
                raise ValueError("suppress forget requires a topic")
            await self._require().add_suppression(topic, request.scope or "private")
            return ForgetResult(removed=0, mode="suppress")
        queue_ids: list[str] = []
        for item_id in request.ids:
            queue_ids.append(
                await self._require().queue_forget(
                    str(item_id), "explicit forget"
                )
            )
        removed = await self._require().forget(request)
        for queue_id in queue_ids:
            await self._require().mark_forget_done(queue_id)
        return ForgetResult(removed=removed, mode="hard" if request.hard else "soft")

    async def consolidate(self, scope: str, now: datetime) -> ConsolidateReport:
        store = self._require()
        scopes = (
            await store.unconsolidated_scopes()
            if scope in {"*", "all", ""}
            else [scope]
        )
        created = 0
        skipped = 0
        for current_scope in scopes:
            events = await store.unconsolidated_events(current_scope)
            if not events:
                continue
            draft = build_episode(events, now, current_scope)
            if draft is None:
                skipped += len(events)
                await store.mark_consolidated(
                    [str(event["id"]) for event in events]
                )
                continue
            record = build_narrative(
                current_scope, [draft.summary], list(draft.event_ids)
            )
            candidate = MemoryCandidate(
                type="episode",
                scope=current_scope,
                privacy="private",
                claim={
                    "subject": current_scope,
                    "predicate": "episode",
                    "object": draft.summary[:200],
                    "value": draft.summary[:200],
                },
                narrative=draft.summary,
                occurred_at=now,
                source=",".join(draft.event_ids),
                confidence=0.8,
                strength=1.0,
                decay_profile="episode",
                extra={"event_count": draft.event_count},
            )
            item_id = await store.upsert_item(candidate)
            await store.record_narrative(
                record.theme, record.summary, list(record.item_ids)
            )
            await store.record_shared_event(
                title=draft.title,
                summary=draft.summary,
                participants=participants_for_scope(current_scope),
                scope=current_scope,
                occurred_at=now.isoformat(),
            )
            await store.mark_consolidated(list(draft.event_ids))
            if item_id:
                created += 1
            else:
                skipped += 1
        return ConsolidateReport(
            episodes_created=created,
            items_updated=0,
            skipped=skipped,
        )

    async def suppression_topics(self) -> dict[str, list[str]]:
        return await self._require().suppression_topics()

    async def list_suppressions(self) -> list[dict[str, str]]:
        return await self._require().list_suppressions()

    async def clear_suppression(self, suppression_id: str) -> bool:
        return await self._require().clear_suppression(suppression_id)

    async def queue_forget(self, item_id: str, reason: str = "") -> str:
        return await self._require().queue_forget(item_id, reason)

    async def remember_shared_event(
        self,
        *,
        title: str,
        summary: str,
        participants: list[str],
        scope: str,
        occurred_at: str | None = None,
    ) -> str:
        return await self._require().remember_shared_event(
            title=title,
            summary=summary,
            participants=participants,
            scope=scope,
            occurred_at=occurred_at,
        )

    async def shared_event_themes(
        self, scope: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        return await self._require().shared_event_themes(scope, limit)

    async def person_profile(self, person_id: str) -> dict[str, Any] | None:
        return await self._require().person_profile(person_id)

    async def insights(self, limit: int = 20) -> dict[str, list[dict]]:
        store = self._require()
        return {
            "conflicts": await store.list_conflicts(limit),
            "people": await store.list_people(limit),
            "shared_events": await store.list_shared_events(limit),
            "narratives": await store.list_narratives(limit),
            "quality_metrics": await store.list_quality_metrics(),
        }

    async def maintain(self, now: datetime) -> dict[str, int]:
        store = self._require()
        retried = 0
        for payload in await store.drain_short_term_candidates():
            if await self.remember(MemoryCandidate(**payload)) is not None:
                retried += 1
        forgot = 0
        for row in await store.pending_forgets():
            await store.forget(ForgetRequest(ids=(str(row["item_id"]),)))
            await store.mark_forget_done(str(row["id"]))
            forgot += 1
        consolidated = 0
        for scope in await store.pending_consolidation_scopes():
            report = await self.consolidate(scope, now)
            consolidated += report.episodes_created
        expired = await store.expire_short_term(now)
        return {
            "retried_short_term": retried,
            "forgot": forgot,
            "consolidated": consolidated,
            "expired_short_term": expired,
        }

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
        if (
            candidate.scope not in MEMORY_SCOPES
            and not candidate.scope.startswith("group:")
            and not candidate.scope.startswith("person:")
        ):
            raise ValueError(f"unknown memory scope: {candidate.scope}")
        if candidate.privacy not in MEMORY_PRIVACY:
            raise ValueError(f"unknown memory privacy: {candidate.privacy}")
        if not 0.0 <= candidate.confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1")
        if not candidate.narrative.strip():
            raise ValueError("memory narrative must not be empty")