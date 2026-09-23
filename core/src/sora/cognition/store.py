from __future__ import annotations

import contextlib
import json
import math
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from sora.cognition.encoding import extract_user_assertions  # noqa: F401


class AssertionStatus(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    DELETED = "deleted"


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


PREPROCESS_VERSION = "cjk-space-v1"


# CJK Unified Ideographs (U+4E00-U+9FFF). Written as escapes so the range does
# not depend on how this file is encoded on disk.
_CJK_START = "\u4e00"
_CJK_END = "\u9fff"
_CJK_TABLE = {code: chr(code) + " " for code in range(0x4E00, 0xA000)}


def preprocess_chinese(s: str, *, version: str = PREPROCESS_VERSION) -> str:
    """Insert a space after each CJK ideograph so FTS5 unicode61 can tokenize.

    ``str.translate`` does the substitution in one C-level pass with no
    intermediate list, which matters because this runs once per FTS term and
    once per retrieved candidate on every turn. The mapping leaves every
    non-CJK character untouched, so the output is byte-identical to the
    previous per-character loop.
    """
    if version != PREPROCESS_VERSION:
        raise ValueError(f"unknown chinese preprocess version: {version}")
    return s.translate(_CJK_TABLE)


@dataclass(frozen=True, slots=True)
class Assertion:
    id: str
    subject: str
    predicate: str
    object: str
    confidence: float
    status: str
    source_evidence_id: str | None
    created_at: str
    updated_at: str

    def display(self) -> str:
        return f"{self.subject}:{self.predicate}={self.object}"


class CognitionStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @contextlib.asynccontextmanager
    async def _tx(self, conn: AsyncConnection | None):
        """Run on the caller's transaction when shared, else open a new one."""
        if conn is not None:
            yield conn
            return
        async with self._engine.begin() as own:
            yield own

    async def append_evidence(
        self,
        *,
        content: str,
        source: str,
        kind: str = "user_turn",
        conversation_id: str | None = None,
        run_id: str | None = None,
        occurred_at: str | None = None,
        message_id: str | None = None,
        _conn: AsyncConnection | None = None,
    ) -> str:
        eid = str(uuid.uuid4())
        ts = _utc_now()
        async with self._tx(_conn) as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO evidence_events
                        (id, conversation_id, run_id, kind, source, content,
                         occurred_at, recorded_at, message_id)
                    VALUES (:id, :cid, :rid, :kind, :src, :content, :occ, :rec, :mid)
                    """
                ),
                {
                    "id": eid,
                    "cid": conversation_id,
                    "rid": run_id,
                    "kind": kind,
                    "src": source,
                    "content": content,
                    "occ": occurred_at or ts,
                    "rec": ts,
                    "mid": message_id,
                },
            )
        return eid

    async def is_tombstoned(self, target_type: str, target_id: str) -> bool:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT 1 FROM memory_tombstones WHERE target_type = :t AND target_id = :i"
                    ),
                    {"t": target_type, "i": target_id},
                )
            ).first()
        return row is not None

    async def tombstone(self, target_type: str, target_id: str, reason: str = "") -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO memory_tombstones (target_type, target_id, reason, created_at)
                    VALUES (:t, :i, :r, :ts)
                    ON CONFLICT(target_id) DO UPDATE SET reason = excluded.reason
                    """
                ),
                {"t": target_type, "i": target_id, "r": reason, "ts": _utc_now()},
            )

    async def upsert_assertion(
        self,
        *,
        subject: str,
        predicate: str,
        object: str,
        source_evidence_id: str | None,
        confidence: float = 1.0,
        _conn: AsyncConnection | None = None,
    ) -> Assertion | None:
        """Commit sourced assertions, preserving independent preferences and revisions."""
        if not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise ValueError("confidence must be between 0 and 1")
        if not all(part.strip() for part in (subject, predicate, object)):
            raise ValueError("assertion fields must not be empty")
        now = _utc_now()
        aid = str(uuid.uuid4())
        async with self._tx(_conn) as conn:
            # Acquire the SQLite writer before checking sources; forget and encoding
            # must not commit against different views of the tombstones.
            await conn.execute(
                text("UPDATE memory_context_state SET revision = revision WHERE id=1")
            )
            evidence_time = now
            evidence_sequence = None
            if source_evidence_id is not None:
                evidence = (
                    await conn.execute(
                        text("SELECT recorded_at, rowid FROM evidence_events WHERE id = :id"),
                        {"id": source_evidence_id},
                    )
                ).first()
                if evidence is None:
                    raise ValueError("unknown source evidence")
                evidence_time = evidence[0]
                evidence_sequence = evidence[1]
                blocked = (
                    await conn.execute(
                        text("""
                        SELECT 1 FROM memory_tombstones
                        WHERE (target_type = 'evidence' AND target_id = :ev)
                           OR (target_type = 'assertion_key' AND target_id = :key
                               AND created_at >= :recorded)
                    """),
                        {
                            "ev": source_evidence_id,
                            "key": f"{subject}:{predicate}",
                            "recorded": evidence_time,
                        },
                    )
                ).first()
                if blocked:
                    return None
                replay = (
                    await conn.execute(
                        text("""
                    SELECT a.status FROM assertions a
                    JOIN assertion_sources s ON s.assertion_id = a.id
                    WHERE s.evidence_id = :ev AND a.subject = :s
                      AND a.predicate = :p AND a.object = :o AND a.status != 'active'
                """),
                        {"ev": source_evidence_id, "s": subject, "p": predicate, "o": object},
                    )
                ).first()
                if replay:
                    return None
            else:
                # Unsourced caller proposals are never treated as explicit user facts.
                confidence = min(confidence, 0.35)
            multi = predicate in {"likes", "dislikes", "name_avoid"}
            opposite = {
                "likes": "dislikes",
                "dislikes": "likes",
                "name_avoid": "name",
                "name": "name_avoid",
            }.get(predicate, predicate)
            prior = (
                (
                    await conn.execute(
                        text("""
                        SELECT a.* FROM assertions a
                        WHERE a.subject = :s AND a.status = 'active'
                          AND ((a.predicate = :p AND (:multi = 0 OR a.object = :o))
                               OR (a.predicate = :opposite AND a.object = :o))
                        ORDER BY a.updated_at DESC
                    """),
                        {
                            "s": subject,
                            "p": predicate,
                            "o": object,
                            "multi": int(multi),
                            "opposite": opposite,
                        },
                    )
                )
                .mappings()
                .all()
            )
            for row in prior:
                if row["predicate"] == predicate and row["object"] == object:
                    if source_evidence_id:
                        await conn.execute(
                            text("""
                            INSERT OR IGNORE INTO assertion_sources
                                (assertion_id, evidence_id, created_at) VALUES (:a, :e, :ts)
                        """),
                            {"a": row["id"], "e": source_evidence_id, "ts": now},
                        )
                        if row["source_evidence_id"] is None:
                            await conn.execute(
                                text("""
                                UPDATE assertions SET source_evidence_id = :ev, confidence = :c,
                                    updated_at = :ts WHERE id = :id
                            """),
                                {
                                    "ev": source_evidence_id,
                                    "c": confidence,
                                    "ts": now,
                                    "id": row["id"],
                                },
                            )
                            row = {
                                **row,
                                "source_evidence_id": source_evidence_id,
                                "confidence": confidence,
                                "updated_at": now,
                            }
                    return _assertion_from_row(row)
                latest_source = (
                    await conn.execute(
                        text("""
                    SELECT MAX(e.rowid) FROM assertion_sources s
                    JOIN evidence_events e ON e.id = s.evidence_id
                    WHERE s.assertion_id = :id
                """),
                        {"id": row["id"]},
                    )
                ).scalar_one()
                if latest_source and (
                    evidence_sequence is None or latest_source > evidence_sequence
                ):
                    return None
            for row in prior:
                await conn.execute(
                    text(
                        """
                        UPDATE assertions
                        SET status = :st, superseded_by = :new, updated_at = :ts
                        WHERE id = :id
                        """
                    ),
                    {
                        "st": AssertionStatus.SUPERSEDED.value,
                        "new": aid,
                        "ts": now,
                        "id": row["id"],
                    },
                )
                await conn.execute(
                    text("DELETE FROM assertion_search WHERE assertion_id = :id"),
                    {"id": row["id"]},
                )
                await conn.execute(
                    text("DELETE FROM embedding_cache WHERE target_id = :id"), {"id": row["id"]}
                )
                await conn.execute(
                    text("""
                    UPDATE index_outbox SET state = 'dropped', payload = NULL
                    WHERE target_id = :id AND state = 'pending'
                """),
                    {"id": row["id"]},
                )
            await conn.execute(
                text(
                    """
                    INSERT INTO assertions
                        (id, subject, predicate, object, confidence, status,
                         source_evidence_id, created_at, updated_at, superseded_by)
                    VALUES
                        (:id, :s, :p, :o, :c, :st, :ev, :ts, :ts, NULL)
                    """
                ),
                {
                    "id": aid,
                    "s": subject,
                    "p": predicate,
                    "o": object,
                    "c": confidence,
                    "st": AssertionStatus.ACTIVE.value,
                    "ev": source_evidence_id,
                    "ts": now,
                },
            )
            if source_evidence_id:
                await conn.execute(
                    text("""
                    INSERT INTO assertion_sources (assertion_id, evidence_id, created_at)
                    VALUES (:a, :e, :ts)
                """),
                    {"a": aid, "e": source_evidence_id, "ts": now},
                )
            await conn.execute(
                text(
                    """
                    INSERT INTO assertion_search
                        (assertion_id, subject, predicate, object)
                    VALUES (:id, :s, :p, :o)
                    """
                ),
                {
                    "id": aid,
                    "s": preprocess_chinese(subject),
                    "p": preprocess_chinese(predicate),
                    "o": preprocess_chinese(object),
                },
            )
        return Assertion(
            id=aid,
            subject=subject,
            predicate=predicate,
            object=object,
            confidence=confidence,
            status=AssertionStatus.ACTIVE.value,
            source_evidence_id=source_evidence_id,
            created_at=now,
            updated_at=now,
        )

    async def search_active(
        self, query: str, limit: int = 8, *, interpreted_as: str | None = None
    ) -> list[Assertion]:
        """Selected facts for a query.

        Callers that also need the retrieval trace id use
        ``search_active_with_trace``; this wrapper keeps the common call site
        free of an unused second return value.
        """
        selected, _trace_id = await self.search_active_with_trace(
            query, limit, interpreted_as=interpreted_as
        )
        return selected

    async def search_active_with_trace(
        self, query: str, limit: int = 8, *, interpreted_as: str | None = None
    ) -> tuple[list[Assertion], str | None]:
        """Selected facts plus the id of the retrieval trace row just written."""
        from sora.cognition.retrieval import retrieve_assertions

        return await retrieve_assertions(
            self._engine, query, limit, interpreted_as=interpreted_as
        )

    async def get_assertions(self, ids: list[str]) -> list[Assertion]:
        if not ids:
            return []
        async with self._engine.connect() as conn:
            rows = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT id, subject, predicate, object, confidence, status,
                                   source_evidence_id, created_at, updated_at
                            FROM assertions WHERE id IN :ids
                            """
                        ).bindparams(bindparam("ids", expanding=True)),
                        {"ids": list(dict.fromkeys(ids))},
                    )
                )
                .mappings()
                .all()
            )
        found = {
            row["id"]: Assertion(
                id=row["id"],
                subject=row["subject"],
                predicate=row["predicate"],
                object=row["object"],
                confidence=float(row["confidence"]),
                status=row["status"],
                source_evidence_id=row["source_evidence_id"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
            for row in rows
        }
        return [found[item] for item in ids if item in found]

    async def prompt_nickname(self, fallback: str | None) -> str | None:
        """Explicit name corrections outrank onboarding, including stale callers."""
        names = await self.search_active("我叫什么名字", limit=1)
        if names and names[0].source_evidence_id:
            return names[0].object
        async with self._engine.connect() as conn:
            changed = (
                await conn.execute(
                    text("""
                    SELECT 1 FROM assertions WHERE subject = 'user'
                    AND (
                        (source_evidence_id IS NOT NULL
                         AND (predicate = 'name' OR (predicate = 'name_avoid' AND object = :name)))
                        OR (status = 'deleted' AND predicate IN ('name', 'name_avoid')
                            AND object = :name)
                    )
                    LIMIT 1
                """),
                    {"name": fallback},
                )
            ).first()
        return None if changed else fallback

    async def list_active_assertions(self, limit: int = 20) -> list[Assertion]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT id, subject, predicate, object, confidence, status,
                               source_evidence_id, created_at, updated_at
                        FROM assertions
                        WHERE status = :st
                        ORDER BY updated_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"st": AssertionStatus.ACTIVE.value, "lim": limit},
                )
            ).all()
        return [
            Assertion(
                id=r[0],
                subject=r[1],
                predicate=r[2],
                object=r[3],
                confidence=float(r[4]),
                status=r[5],
                source_evidence_id=r[6],
                created_at=r[7],
                updated_at=r[8],
            )
            for r in rows
        ]

    async def forget_assertion(self, assertion_id: str, reason: str = "user_forget") -> bool:
        from sora.cognition.lifecycle import forget_assertion

        return await forget_assertion(self._engine, assertion_id, reason)

    async def explain(self, assertion_id: str) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            row = (
                (
                    await conn.execute(
                        text("SELECT * FROM assertions WHERE id = :id"), {"id": assertion_id}
                    )
                )
                .mappings()
                .first()
            )
            if row is None or row["status"] == AssertionStatus.DELETED:
                return None
            sources = (
                (
                    await conn.execute(
                        text("""
                SELECT e.id, e.kind, e.source, e.content, e.occurred_at,
                       e.conversation_id, e.message_id
                FROM assertion_sources s JOIN evidence_events e ON e.id = s.evidence_id
                WHERE s.assertion_id = :id
                  AND NOT EXISTS (SELECT 1 FROM memory_tombstones t
                                  WHERE t.target_type = 'evidence' AND t.target_id = e.id)
                ORDER BY e.recorded_at
            """),
                        {"id": assertion_id},
                    )
                )
                .mappings()
                .all()
            )
            revisions = (
                (
                    await conn.execute(
                        text("""
                SELECT id, predicate, object, status, created_at FROM assertions
                WHERE superseded_by = :id AND status != 'deleted'
                ORDER BY created_at
            """),
                        {"id": assertion_id},
                    )
                )
                .mappings()
                .all()
            )
        return {
            "assertion": dict(row),
            "sources": [dict(s) for s in sources],
            "previous_versions": [dict(r) for r in revisions],
            "epistemic_kind": "user_statement" if sources else "unsourced",
        }

    async def save_working_memory(
        self,
        *,
        conversation_id: str | None,
        retrieved: list[dict[str, Any]],
        recent: list[dict[str, Any]],
    ) -> None:
        now = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO working_memory
                        (id, conversation_id, retrieved_json, recent_json, updated_at)
                    VALUES (1, :cid, :ret, :rec, :ts)
                    ON CONFLICT(id) DO UPDATE SET
                        conversation_id = excluded.conversation_id,
                        retrieved_json = excluded.retrieved_json,
                        recent_json = excluded.recent_json,
                        updated_at = excluded.updated_at
                    """
                ),
                {
                    "cid": conversation_id,
                    "ret": json.dumps(retrieved, ensure_ascii=False),
                    "rec": json.dumps(recent, ensure_ascii=False),
                    "ts": now,
                },
            )

    async def load_working_memory(self) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT conversation_id, retrieved_json, recent_json, updated_at "
                        "FROM working_memory WHERE id = 1"
                    )
                )
            ).first()
        if row is None:
            return None
        return {
            "conversation_id": row[0],
            "retrieved": json.loads(row[1] or "[]"),
            "recent": json.loads(row[2] or "[]"),
            "updated_at": row[3],
        }

    async def user_model_facts(self, limit: int = 200) -> list[dict[str, Any]]:
        """Read-only UserModel facts view (C0): active user-subject assertions only.

        Bounded on purpose. This is a view for a snapshot/status payload, not the
        retrieval path, and it had no limit: on a database with 10000 facts it
        materialised and serialised every row, costing 53 ms and growing linearly.
        Callers that need everything should page explicitly.
        """
        try:
            bounded = max(1, min(2000, int(limit)))
        except (TypeError, ValueError, OverflowError):
            bounded = 200
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT id, subject, predicate, object, confidence, updated_at
                        FROM assertions
                        WHERE subject = 'user' AND status = :st
                        ORDER BY updated_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"st": AssertionStatus.ACTIVE.value, "lim": bounded},
                )
            ).all()
        return [
            {
                "id": r[0],
                "subject": r[1],
                "predicate": r[2],
                "object": r[3],
                "confidence": float(r[4]),
                "updated_at": r[5],
            }
            for r in rows
        ]


def _assertion_from_row(row: Any) -> Assertion:
    return Assertion(**{name: row[name] for name in Assertion.__dataclass_fields__})
