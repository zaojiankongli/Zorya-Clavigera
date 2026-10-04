from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

_PRIVATE_CUE = re.compile(r"(?:我先记一下|默默记下|先不说|心里想)")


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


async def add_thought_on(
    conn: Any, *, content: str, kind: str = "note", visibility: str = "private"
) -> dict[str, Any]:
    tid = str(uuid.uuid4())
    await conn.execute(
        text(
            """
            INSERT INTO inner_thoughts
                (thought_id, kind, content, visibility, status, created_at)
            VALUES (:id, :k, :c, :v, 'open', :ts)
            """
        ),
        {"id": tid, "k": kind, "c": content.strip(), "v": visibility, "ts": _utc_now()},
    )
    return {
        "thought_id": tid,
        "kind": kind,
        "content": content.strip(),
        "visibility": visibility,
        "status": "open",
    }


class InnerLifeStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def add_thought(
        self, *, content: str, kind: str = "note", visibility: str = "private"
    ) -> dict[str, Any]:
        async with self._engine.begin() as conn:
            return await add_thought_on(
                conn, content=content, kind=kind, visibility=visibility
            )

    async def list_private(self, limit: int = 20) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT thought_id, kind, content, visibility, status, created_at
                        FROM inner_thoughts
                        WHERE visibility = 'private' AND status = 'open'
                        ORDER BY created_at DESC LIMIT :lim
                        """
                    ),
                    {"lim": limit},
                )
            ).all()
        return [
            {
                "thought_id": r[0],
                "kind": r[1],
                "content": r[2],
                "visibility": r[3],
                "status": r[4],
                "created_at": r[5],
            }
            for r in rows
        ]

    async def decide_share(
        self, thought_id: str, *, share: bool, reason: str = ""
    ) -> dict[str, Any]:
        decided = "share" if share else "hide"
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE inner_thoughts SET visibility = :v WHERE thought_id = :id"),
                {"v": "shared" if share else "private", "id": thought_id},
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO share_decisions
                        (decision_id, thought_id, decided, reason, created_at)
                    VALUES (:d, :t, :dec, :r, :ts)
                    """
                ),
                {
                    "d": str(uuid.uuid4()),
                    "t": thought_id,
                    "dec": decided,
                    "r": reason,
                    "ts": _utc_now(),
                },
            )
        return {"thought_id": thought_id, "decided": decided}

    async def public_export(self, thought_id: str) -> str | None:
        """The ONLY path for inner content to leave the inner layer (11.9).

        Cross-layer export requires BOTH: the thought's visibility is
        ``shared`` AND the LATEST recorded decision in ``share_decisions``
        is ``share`` — the latest decision is what counts, so a later hide
        re-seals even if an earlier share row exists (share → hide → regret
        must not resurrect old consent). Anything else returns None;
        callers must treat None as "does not leave", never as empty content.
        """
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT content, visibility FROM inner_thoughts "
                        "WHERE thought_id = :id AND status = 'open'"
                    ),
                    {"id": thought_id},
                )
            ).first()
            if row is None or row[1] != "shared":
                return None
            decision = (
                await conn.execute(
                    text(
                        "SELECT decided FROM share_decisions "
                        "WHERE thought_id = :id "
                        # The tiebreaker must be insertion order, not identity. On a
                        # Windows clock two decisions can share a created_at tick, and
                        # ordering a tie by the random decision_id picked which one read
                        # as "latest" by chance -- a hide losing to the earlier share,
                        # which exported private content roughly one run in three.
                        "ORDER BY created_at DESC, rowid DESC LIMIT 1"
                    ),
                    {"id": thought_id},
                )
            ).first()
        if decision is None or decision[0] != "share":
            return None
        return str(row[0])

    def maybe_capture_private(self, user_text: str) -> str | None:
        """Rule: private cue in companion-side content is not auto-derived from user facts."""
        # reserved for future companion-generated thoughts
        if _PRIVATE_CUE.search(user_text):
            return user_text
        return None
