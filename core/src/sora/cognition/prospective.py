"""Prospective intentions: a cue may propose an action once.

Expired, completed, and forgotten intentions stay closed. Asking again does not
reopen them, and a forgotten source cannot be proposed.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


async def remember_on(
    conn: AsyncConnection,
    *,
    cue: str,
    action: str,
    due_at: str | None = None,
    source_evidence_id: str | None = None,
) -> dict[str, Any]:
    cue = cue.strip()
    action = action.strip()
    if not cue or not action:
        raise ValueError("intention requires a cue and an action")
    now = _utc_now()
    intention_id = str(uuid.uuid4())
    await conn.execute(
        text(
            """
            INSERT INTO prospective_intentions
                (intention_id, cue, action, due_at, status,
                 source_evidence_id, created_at, updated_at)
            VALUES (:id, :cue, :action, :due, 'open', :src, :ts, :ts)
            """
        ),
        {
            "id": intention_id,
            "cue": cue,
            "action": action,
            "due": due_at,
            "src": source_evidence_id,
            "ts": now,
        },
    )
    return {
        "intention_id": intention_id,
        "cue": cue,
        "action": action,
        "due_at": due_at,
        "status": "open",
        "source_evidence_id": source_evidence_id,
        "created_at": now,
        "updated_at": now,
    }


class ProspectiveStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def remember(
        self,
        *,
        cue: str,
        action: str,
        due_at: str | None = None,
        source_evidence_id: str | None = None,
    ) -> dict[str, Any]:
        cue = cue.strip()
        action = action.strip()
        if not cue or not action:
            raise ValueError("intention requires a cue and an action")
        async with self._engine.begin() as conn:
            saved = await remember_on(
                conn,
                cue=cue,
                action=action,
                due_at=due_at,
                source_evidence_id=source_evidence_id,
            )
        return await self.get(saved["intention_id"])

    async def get(self, intention_id: str) -> dict[str, Any]:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT * FROM prospective_intentions WHERE intention_id = :id"),
                    {"id": intention_id},
                )
            ).mappings().one()
        return dict(row)

    async def complete(self, intention_id: str) -> None:
        await self._close(intention_id, "completed")

    async def forget(self, intention_id: str) -> None:
        await self._close(intention_id, "forgotten")

    async def _close(self, intention_id: str, status: str) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE prospective_intentions
                    SET status = :status, updated_at = :ts
                    WHERE intention_id = :id AND status = 'open'
                    """
                ),
                {"status": status, "ts": _utc_now(), "id": intention_id},
            )

    async def propose(self, *, cue: str, now: str) -> list[dict[str, Any]]:
        """Return still-open matching cues and close the ones whose due time passed."""
        cue = cue.strip()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE prospective_intentions
                    SET status = 'expired', updated_at = :now
                    WHERE status = 'open' AND due_at IS NOT NULL AND due_at < :now
                    """
                ),
                {"now": now},
            )
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT intention_id, cue, action, due_at, source_evidence_id
                        FROM prospective_intentions
                        WHERE status = 'open'
                          AND (cue = :cue OR instr(:cue, cue) > 0)
                          AND (due_at IS NULL OR due_at >= :now)
                          AND (
                            source_evidence_id IS NULL
                            OR NOT EXISTS (
                              SELECT 1 FROM memory_tombstones t
                              WHERE t.target_id = source_evidence_id
                                AND t.target_type IN ('evidence', 'evidence_event')
                            )
                          )
                        ORDER BY created_at
                        """
                    ),
                    {"cue": cue, "now": now},
                )
            ).mappings().all()
        return [dict(row) for row in rows]
