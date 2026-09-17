from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


class AssertionStatus(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    DELETED = "deleted"


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def preprocess_chinese(s: str) -> str:
    """Insert spaces between CJK chars so FTS5 unicode61 can tokenize Chinese."""
    out: list[str] = []
    for ch in s:
        if "一" <= ch <= "鿿":
            out.append(ch)
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out)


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

    async def append_evidence(
        self,
        *,
        content: str,
        source: str,
        kind: str = "user_turn",
        conversation_id: str | None = None,
        run_id: str | None = None,
        occurred_at: str | None = None,
    ) -> str:
        eid = str(uuid.uuid4())
        ts = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO evidence_events
                        (id, conversation_id, run_id, kind, source, content,
                         occurred_at, recorded_at)
                    VALUES (:id, :cid, :rid, :kind, :src, :content, :occ, :rec)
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
    ) -> Assertion | None:
        """Create or supersede assertion. Returns None if tombstoned."""
        key = f"{subject}:{predicate}"
        if await self.is_tombstoned("assertion_key", key):
            return None
        now = _utc_now()
        aid = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            # supersede prior actives with same subject+predicate
            prior = (
                await conn.execute(
                    text(
                        """
                        SELECT id FROM assertions
                        WHERE subject = :s AND predicate = :p AND status = :st
                        """
                    ),
                    {"s": subject, "p": predicate, "st": AssertionStatus.ACTIVE.value},
                )
            ).all()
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
                        "id": row[0],
                    },
                )
                await conn.execute(
                    text("DELETE FROM assertion_search WHERE assertion_id = :id"),
                    {"id": row[0]},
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

    async def search_active(self, query: str, limit: int = 8) -> list[Assertion]:
        q = preprocess_chinese(query.strip())
        if not q:
            return []
        # Also try raw query for latin tokens
        candidates: list[str] = []
        for part in (q, query.strip()):
            if part and part not in candidates:
                candidates.append(part)
        found: list[Assertion] = []
        seen: set[str] = set()
        async with self._engine.connect() as conn:
            for cand in candidates:
                try:
                    rows = (
                        await conn.execute(
                            text(
                                """
                                SELECT a.id, a.subject, a.predicate, a.object, a.confidence,
                                       a.status, a.source_evidence_id, a.created_at, a.updated_at
                                FROM assertion_search s
                                JOIN assertions a ON a.id = s.assertion_id
                                WHERE assertion_search MATCH :q
                                  AND a.status = :st
                                LIMIT :lim
                                """
                            ),
                            {"q": cand, "st": AssertionStatus.ACTIVE.value, "lim": limit},
                        )
                    ).all()
                except Exception:
                    continue
                for r in rows:
                    if r[0] in seen:
                        continue
                    seen.add(r[0])
                    found.append(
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
                    )
                if len(found) >= limit:
                    break
        return found[:limit]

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
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text("SELECT subject, predicate FROM assertions WHERE id = :id"),
                    {"id": assertion_id},
                )
            ).first()
            if row is None:
                return False
            await conn.execute(
                text(
                    """
                    UPDATE assertions SET status = :st, updated_at = :ts
                    WHERE id = :id
                    """
                ),
                {"st": AssertionStatus.DELETED.value, "ts": _utc_now(), "id": assertion_id},
            )
            await conn.execute(
                text("DELETE FROM assertion_search WHERE assertion_id = :id"),
                {"id": assertion_id},
            )
            key = f"{row[0]}:{row[1]}"
            await conn.execute(
                text(
                    """
                    INSERT INTO memory_tombstones (target_type, target_id, reason, created_at)
                    VALUES ('assertion_key', :k, :r, :ts)
                    ON CONFLICT(target_id) DO UPDATE SET reason = excluded.reason
                    """
                ),
                {"k": key, "r": reason, "ts": _utc_now()},
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO memory_tombstones (target_type, target_id, reason, created_at)
                    VALUES ('assertion', :k, :r, :ts)
                    ON CONFLICT(target_id) DO UPDATE SET reason = excluded.reason
                    """
                ),
                {"k": assertion_id, "r": reason, "ts": _utc_now()},
            )
        return True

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

    async def user_model_facts(self) -> list[dict[str, Any]]:
        """Read-only UserModel facts view (C0): active user-subject assertions only."""
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT id, subject, predicate, object, confidence, updated_at
                        FROM assertions
                        WHERE subject = 'user' AND status = :st
                        ORDER BY updated_at DESC
                        """
                    ),
                    {"st": AssertionStatus.ACTIVE.value},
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


# --- rule-based extraction (user-stated only) ---

_NICKNAME = re.compile(r"(?:请?叫我|我叫|我是|我的名字是|称呼我)\s*([^\s，。,。！？!?]{1,16})")
_LIKE = re.compile(r"(?:我(?:很)?喜欢|我爱)\s*([^\s，。,。！？!?]{1,24})")
_DISLIKE = re.compile(r"(?:我不喜欢|我讨厌)\s*([^\s，。,。！？!?]{1,24})")
_LIVE = re.compile(r"(?:我(?:住|住在|住在)在?)\s*([^\s，。,。！？!?]{1,24})")
_DONT_CALL = re.compile(r"(?:别叫我|不要叫我|请不要叫我)\s*([^\s，。,。！？!?]{1,16})")


def extract_user_assertions(message: str) -> list[dict[str, str]]:
    """Explicit user self-statements only. Never invent facts."""
    text_in = message.strip()
    if not text_in:
        return []
    out: list[dict[str, str]] = []
    for m in _DONT_CALL.finditer(text_in):
        out.append({"subject": "user", "predicate": "name", "object": f"(not {m.group(1)})"})
    for m in _NICKNAME.finditer(text_in):
        # skip if this span is the dont-call target already handled
        out.append({"subject": "user", "predicate": "name", "object": m.group(1)})
    for m in _LIKE.finditer(text_in):
        out.append({"subject": "user", "predicate": "likes", "object": m.group(1)})
    for m in _DISLIKE.finditer(text_in):
        out.append({"subject": "user", "predicate": "dislikes", "object": m.group(1)})
    for m in _LIVE.finditer(text_in):
        out.append({"subject": "user", "predicate": "lives_in", "object": m.group(1)})
    # dedupe by key keeping last
    dedup: dict[tuple[str, str], dict[str, str]] = {}
    for item in out:
        dedup[(item["subject"], item["predicate"])] = item
    return list(dedup.values())
