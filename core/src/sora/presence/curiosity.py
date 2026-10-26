"""她想知道的事 (product spec §2): a queue of questions she wants to ask later.

P-203. A curiosity is NOT a memory and not a goal: it is one line she has not asked
yet, with a source so the person can see where it came from. Three states only --
`open`, `asked`, `dropped` -- and only `open` rows are offered. The producer is her
own step path (nothing here invents a question on behalf of the person); this store
is what the producer writes to and what the surfaces read.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.store.db import ensure_curiosity_tables

CURIOSITY_STATUSES: tuple[str, ...] = ("open", "asked", "dropped")


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


CURIOSITY_ORIGINS = ("her", "person")


def _kind(value: str) -> str:
    """P-240: the only two answers to whose idea it was.

    The database has a CHECK; this keeps the code honest before the insert so a
    typo fails here rather than as a constraint error with no context.
    """
    text = (value or "").strip().lower()
    if text not in CURIOSITY_ORIGINS:
        raise ValueError("unknown curiosity origin: " + repr(value))
    return text


class CuriosityStore:
    """Open questions, the two decisions a person can make on one, and a count."""

    def __init__(self, engine: AsyncEngine, *, clock: Any | None = None) -> None:
        self._engine = engine
        self._clock = clock

    async def ensure_schema(self) -> None:
        async with self._engine.begin() as conn:
            await ensure_curiosity_tables(conn)

    def _now(self) -> str:
        if self._clock is not None and hasattr(self._clock, "now"):
            return self._clock.now().isoformat()
        return _utc_now()

    async def add(
        self, *, text_: str, origin_kind: str, source: str = ""
    ) -> dict[str, Any]:
        """Queue one question. Empty text is refused: a blank curiosity is not a thought.

        P-241: `origin_kind` has NO default. It used to default to "her", which meant
        a caller could forget it and the queue would quietly attribute the question to
        her -- the one direction a wrong default must never take.
        """

        line = (text_ or "").strip()
        if not line:
            raise ValueError("a curiosity needs a question")
        row = {
            "id": str(uuid.uuid4()),
            "text": line,
            "source": (source or "").strip(),
            "origin_kind": _kind(origin_kind),
            "status": "open",
            "created_at": self._now(),
            "decided_at": None,
        }
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO companion_curiosity
                        (id, text, source, origin_kind, status, created_at, decided_at)
                    VALUES (:id, :text, :source, :origin_kind, :status, :created_at,
                            :decided_at)
                    """
                ),
                row,
            )
        return row

    async def list_open(self, limit: int = 20) -> list[dict[str, Any]]:
        bounded = max(1, min(int(limit), 50))
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT id, text, source, origin_kind, status, created_at, decided_at
                        FROM companion_curiosity
                        WHERE status = 'open'
                        ORDER BY created_at, rowid
                        LIMIT :lim
                        """
                    ),
                    {"lim": bounded},
                )
            ).mappings().all()
        return [dict(row) for row in rows]

    async def count_open(self) -> int:
        async with self._engine.connect() as conn:
            total = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM companion_curiosity WHERE status = 'open'")
                )
            ).scalar_one()
        return int(total)

    async def list_decided(self, limit: int = 200) -> list[dict[str, Any]]:
        """The rows that were decided, newest first (P-205).

        The producer needs this: "asked last week" and "the person said not now" are
        different answers, and only the second one is final.
        """

        bounded = max(1, min(int(limit), 500))
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT id, text, source, origin_kind, status, created_at, decided_at
                        FROM companion_curiosity
                        WHERE status != 'open'
                        ORDER BY decided_at DESC, rowid DESC
                        LIMIT :lim
                        """
                    ),
                    {"lim": bounded},
                )
            ).mappings().all()
        return [dict(row) for row in rows]

    async def count_decided(self) -> int:
        """How many rows were decided, regardless of how many the read returned.

        P-214: the panel lists ten; 「还有 N 条」 has to be measured against this, not
        against the slice (P-187/P-188/P-189 discipline, one more list).
        """

        async with self._engine.connect() as conn:
            total = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM companion_curiosity WHERE status != 'open'")
                )
            ).scalar_one()
        return int(total)

    async def decide(self, curiosity_id: str, *, ask: bool) -> dict[str, Any] | None:
        """Mark one asked (she said it out loud) or dropped (the person said not now).

        Returning None means "no such open row": an already-decided question cannot be
        decided twice, and pretending otherwise would let a caller claim a state change
        that never happened.
        """

        status = "asked" if ask else "dropped"
        async with self._engine.begin() as conn:
            result = await conn.execute(
                text(
                    """
                    UPDATE companion_curiosity
                    SET status = :status, decided_at = :when
                    WHERE id = :id AND status = 'open'
                    """
                ),
                {"status": status, "when": self._now(), "id": curiosity_id},
            )
            if not result.rowcount:
                return None
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT id, text, source, origin_kind, status, created_at, decided_at
                        FROM companion_curiosity WHERE id = :id
                        """
                    ),
                    {"id": curiosity_id},
                )
            ).mappings().first()
        return dict(row) if row is not None else None