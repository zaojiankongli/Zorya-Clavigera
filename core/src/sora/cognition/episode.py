"""Episode lifecycle: a committed stretch of shared experience (roadmap 11.3).

Episodes link raw evidence into a continuing/closed story with participants,
a subjective summary and an optional shared-activity id. Evidence references
must exist and not be tombstoned (typed source validation). Reopening a later
session continues the same episode so crossing days restarts the original
artifact and its next step, not a fresh anonymous unit.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from sora.cognition.sources import validate_refs


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class EpisodeStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def create_episode(
        self,
        *,
        title: str,
        evidence_refs: list[str],
        summary: str = "",
        participants: list[str] | None = None,
        activity_id: str | None = None,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        async with self._engine.begin() as conn:
            return await create_episode_on(
                conn,
                title=title,
                evidence_refs=evidence_refs,
                summary=summary,
                participants=participants,
                activity_id=activity_id,
                conversation_id=conversation_id,
            )

    async def continue_episode(
        self, *, episode_id: str, evidence_refs: list[str]
    ) -> dict[str, Any] | None:
        async with self._engine.begin() as conn:
            return await continue_episode_on(conn, episode_id, evidence_refs)

    async def close_episode(self, *, episode_id: str) -> dict[str, Any] | None:
        async with self._engine.begin() as conn:
            return await close_episode_on(conn, episode_id)

    async def get_episode(self, *, episode_id: str) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            return await get_episode_conn(conn, episode_id)

    async def get_episode_by_activity(
        self, *, activity_id: str
    ) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT id FROM episodes "
                        "WHERE activity_id = :aid AND status = 'active' "
                        "ORDER BY started_at DESC LIMIT 1"
                    ),
                    {"aid": activity_id},
                )
            ).first()
            if row is None:
                return None
            return await get_episode_conn(conn, row[0])

    async def candidates_for(self, text_value: str, *, limit: int = 2) -> list[dict[str, str]]:
        """Open episodes whose title appears in the text. No embedding lookup."""
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT id, title, subjective_summary
                        FROM episodes
                        WHERE status = 'active' AND closure_state = 'open'
                          AND instr(:q, title) > 0
                        ORDER BY started_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"q": text_value, "lim": limit},
                )
            ).all()
        return [
            {
                "episode_id": row[0],
                "title": row[1],
                "summary": row[2] or "",
                "route": "fts_title",
            }
            for row in rows
        ]

    async def list_open(self, *, limit: int = 10) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT id, title, subjective_summary, closure_state, started_at "
                        "FROM episodes WHERE status = 'active' AND closure_state = 'open' "
                        "ORDER BY started_at DESC LIMIT :lim"
                    ),
                    {"lim": limit},
                )
            ).mappings().all()
        return [
            {
                "episode_id": r["id"],
                "title": r["title"],
                "subjective_summary": r["subjective_summary"],
                "closure_state": r["closure_state"],
                "started_at": r["started_at"],
            }
            for r in rows
        ]


async def create_episode_on(
    conn: AsyncConnection,
    *,
    title: str,
    evidence_refs: list[str],
    summary: str = "",
    participants: list[str] | None = None,
    activity_id: str | None = None,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    title = title.strip()
    if not title:
        raise ValueError("episode requires a title")
    await validate_refs(conn, evidence_refs)
    eid = str(uuid.uuid4())
    now = _utc_now()
    await conn.execute(
        text(
            """
            INSERT INTO episodes
                (id, title, summary, conversation_id, started_at, status,
                 participants_json, activity_id, subjective_summary, closure_state)
            VALUES (:id, :title, :summary, :cid, :ts, 'active', :parts, :aid, :ss, 'open')
            """
        ),
        {
            "id": eid,
            "title": title,
            "summary": "",
            "cid": conversation_id,
            "ts": now,
            "parts": json.dumps(participants or [], ensure_ascii=False),
            "aid": activity_id,
            "ss": summary.strip(),
        },
    )
    await _link_evidence(conn, eid, evidence_refs)
    return await get_episode_conn(conn, eid)


async def continue_episode_on(
    conn: AsyncConnection, episode_id: str, evidence_refs: list[str]
) -> dict[str, Any] | None:
    await validate_refs(conn, evidence_refs)
    row = (
        await conn.execute(
            text("SELECT status, closure_state FROM episodes WHERE id = :id"),
            {"id": episode_id},
        )
    ).first()
    if row is None:
        return None
    if row[0] != "active" or row[1] != "open":
        raise ValueError("episode is not open")
    await _link_evidence(conn, episode_id, evidence_refs)
    return await get_episode_conn(conn, episode_id)


async def close_episode_on(
    conn: AsyncConnection, episode_id: str
) -> dict[str, Any] | None:
    row = (
        await conn.execute(
            text("SELECT status FROM episodes WHERE id = :id"), {"id": episode_id}
        )
    ).first()
    if row is None:
        return None
    await conn.execute(
        text(
            """
            UPDATE episodes
            SET status = 'closed', closure_state = 'closed', ended_at = :ts
            WHERE id = :id
            """
        ),
        {"ts": _utc_now(), "id": episode_id},
    )
    return await get_episode_conn(conn, episode_id)


async def _link_evidence(conn: AsyncConnection, episode_id: str, refs: list[str]) -> None:
    for ref in refs:
        if ref.startswith("evidence:"):
            await conn.execute(
                text(
                    "INSERT OR IGNORE INTO episode_evidence (episode_id, evidence_id) "
                    "VALUES (:eid, :ev)"
                ),
                {"eid": episode_id, "ev": ref.split(":", 1)[-1]},
            )


async def get_episode_conn(conn: AsyncConnection, episode_id: str) -> dict[str, Any] | None:
    row = (
        await conn.execute(
            text(
                "SELECT id, title, summary, conversation_id, started_at, ended_at, status, "
                "participants_json, activity_id, subjective_summary, closure_state "
                "FROM episodes WHERE id = :id"
            ),
            {"id": episode_id},
        )
    ).first()
    if row is None:
        return None
    evidence = (
        await conn.execute(
            text(
                """
                SELECT e.id, e.kind, e.source, e.content, e.occurred_at
                FROM episode_evidence ee JOIN evidence_events e ON e.id = ee.evidence_id
                WHERE ee.episode_id = :id
                ORDER BY e.recorded_at
                """
            ),
            {"id": episode_id},
        )
    ).mappings().all()
    appraisals = (
        await conn.execute(
            text(
                """
                SELECT appraisal_id, event_ref, perspective, pleasantness,
                       goal_congruence, agency, controllability, certainty,
                       trust_implication, meaning, confidence, episode_id,
                       supersedes_id, status, revision, created_at
                FROM appraisals
                WHERE episode_id = :id AND status = 'active'
                ORDER BY created_at
                """
            ),
            {"id": episode_id},
        )
    ).mappings().all()
    return {
        "episode_id": row[0],
        "title": row[1],
        "summary": row[2],
        "conversation_id": row[3],
        "started_at": row[4],
        "ended_at": row[5],
        "status": row[6],
        "participants": json.loads(row[7] or "[]"),
        "activity_id": row[8],
        "subjective_summary": row[9],
        "closure_state": row[10],
        "evidence": [dict(e) for e in evidence],
        "appraisals": [dict(a) for a in appraisals],
    }