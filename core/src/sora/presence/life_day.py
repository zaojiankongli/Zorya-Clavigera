"""「她的一天」 -- a factual record of what she actually did today.

Design: ``docs/compose/spec/her-day-20261015.md``; the table's single-source
DDL lives in :func:`sora.store.db.ensure_life_day_tables` (migration 0050).

Discipline:

- **One row per fact that already happened and is stored elsewhere.** A finished
  step leaves an artifact; a recorded schedule exception changes
  ``companion_life_state``. This module does not re-decide anything -- it is the
  day view of those facts, so 「你今天做了什么」 can be answered from data.
- **Not a diary and not a narrative.** No prose is generated here: ``summary``
  is a short factual line written at the moment the fact was committed, and it
  is bounded (whitespace collapsed, 200 characters max). Plans, moods and
  absences never become rows -- an empty day is honestly empty.
- **In her own voice.** The row records *her* work, so it is written in the
  first person ("我把「…」往前推了一步"). The facts do not change -- only the
  speaker changes. The surface that shows these rows is titled 「她今天」, and a
  third-person line under that heading reads as a status report about a system
  rather than as one person's day.
- **Local day boundary.** ``day`` is the local ISO date of the moment the fact
  happened, so 「今天」 in chat and on the life card mean the same local day.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text

from sora.store.db import ensure_life_day_tables

#: Facts a day row may describe. ``step_completed`` is a finished step whose
#: artifact is committed in the same transaction; ``schedule`` is a recorded
#: schedule exception (a leave, a rest day worked through, a late finish).
LIFE_DAY_KINDS: tuple[str, ...] = ("step_completed", "schedule")

_ORIGINS: tuple[str, ...] = ("companion", "user")

_SUMMARY_WIDTH = 200


def _local(moment: datetime | None) -> datetime:
    """Return an aware local datetime (naive input is read as local time)."""

    if moment is None:
        return datetime.now().astimezone()
    return moment.astimezone()


def _day_of(moment: datetime) -> str:
    """Local ISO date of ``moment`` -- the day boundary the record uses."""

    return moment.astimezone().date().isoformat()


def _bounded_summary(summary: str) -> str:
    """Collapse whitespace and cap the line; empty stays empty.

    A day row is a single factual line. Writers pass what happened ("完成了一步：
    ..."); anything longer is cut with an ellipsis rather than stored whole, so
    no reader can mistake the record for prose.
    """

    line = " ".join(str(summary).split())
    if len(line) <= _SUMMARY_WIDTH:
        return line
    return line[: _SUMMARY_WIDTH - 1].rstrip() + "…"


async def insert_life_day_event_on(
    conn,
    *,
    kind: str,
    summary: str,
    project_id: str | None = None,
    origin: str = "companion",
    at: datetime | None = None,
) -> str:
    """Append one factual row inside the caller's transaction; returns its id.

    Callers commit this in the *same* transaction as the fact itself (a step's
    artifact and its day row land together or not at all). Returns ``""`` --
    writing nothing -- when the line is empty; a day row is never a placeholder.
    """

    if kind not in LIFE_DAY_KINDS:
        raise ValueError(f"unknown day event kind: {kind}")
    if origin not in _ORIGINS:
        raise ValueError(f"unknown day event origin: {origin}")
    line = _bounded_summary(summary)
    if not line:
        return ""
    moment = _local(at)
    event_id = uuid.uuid4().hex
    await conn.execute(
        text(
            """
            INSERT INTO life_day_events
                (event_id, day, kind, summary, project_id, origin, created_at)
            VALUES
                (:event_id, :day, :kind, :summary, :project_id, :origin,
                 :created_at)
            """
        ),
        {
            "event_id": event_id,
            "day": _day_of(moment),
            "kind": kind,
            "summary": line,
            "project_id": project_id,
            "origin": origin,
            "created_at": moment.astimezone(UTC).isoformat(),
        },
    )
    return event_id


class LifeDayStore:
    """Read/write surface for the day record.

    Writers that already hold a transaction use
    :func:`insert_life_day_event_on`; :meth:`append` is the standalone path for
    callers that do not.
    """

    def __init__(self, engine) -> None:
        self._engine = engine

    async def ensure_schema(self) -> None:
        async with self._engine.begin() as conn:
            await ensure_life_day_tables(conn)

    async def append(
        self,
        *,
        kind: str,
        summary: str,
        project_id: str | None = None,
        origin: str = "companion",
        at: datetime | None = None,
    ) -> str:
        async with self._engine.begin() as conn:
            return await insert_life_day_event_on(
                conn,
                kind=kind,
                summary=summary,
                project_id=project_id,
                origin=origin,
                at=at,
            )

    async def today(
        self, now: datetime | None = None, *, limit: int = 6
    ) -> list[dict[str, Any]]:
        """Today's rows in the order they happened (oldest first)."""

        moment = _local(now)
        bounded = max(1, min(int(limit), 20))
        async with self._engine.connect() as conn:
            rows = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT event_id, kind, summary, project_id, origin,
                                   created_at
                            FROM life_day_events
                            WHERE day = :day
                            ORDER BY created_at, rowid
                            LIMIT :lim
                            """
                        ),
                        {"day": _day_of(moment), "lim": bounded},
                    )
                )
                .mappings()
                .all()
            )
        return [
            {
                "event_id": str(row["event_id"]),
                "kind": str(row["kind"]),
                "summary": str(row["summary"]),
                "project_id": row["project_id"],
                "origin": str(row["origin"]),
                "at": str(row["created_at"]),
            }
            for row in rows
        ]
