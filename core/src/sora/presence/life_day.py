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

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text

from sora.presence.temporal import LocalClock
from sora.store.db import ensure_life_day_tables

logger = logging.getLogger(__name__)

#: Facts a day row may describe. ``step_completed`` is a finished step whose
#: artifact is committed in the same transaction; ``schedule`` is a recorded
#: schedule exception (a leave, a rest day worked through, a late finish).
LIFE_DAY_KINDS: tuple[str, ...] = ("step_completed", "schedule")

_ORIGINS: tuple[str, ...] = ("companion", "user")

_SUMMARY_WIDTH = 200


def _local(moment: datetime | None, local_clock: Any | None = None) -> datetime:
    """Return an aware local datetime (naive input is read as local time)."""

    clock = local_clock or LocalClock()
    if moment is None:
        return clock.to_instant(clock.to_local(datetime.now(UTC)))
    return clock.to_instant(clock.to_local(moment))


def _day_of(moment: datetime, local_clock: Any | None = None) -> str:
    """Local ISO date of ``moment`` -- the day boundary the record uses.

    The local zone is a parameter, not a global: the machine's zone is one
    fact, and a test that moves it has to be able to say so (the clock-change
    slice, temporal-rituals §5 step 3). In production it is the OS's own rules.
    """

    clock = local_clock or LocalClock()
    return clock.to_local(moment).date().isoformat()


def _as_aware(stamp: str | None) -> datetime | None:
    """An ISO stamp as an aware UTC datetime, or None when it is not one.

    ``created_at`` is written in UTC, so a naive stamp read back is UTC too.
    """

    if not stamp:
        return None
    try:
        moment = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment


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
    local_clock: Any | None = None,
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
    moment = _local(at, local_clock)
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
            "day": _day_of(moment, local_clock),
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

    def __init__(self, engine, *, local_clock: Any | None = None) -> None:
        self._engine = engine
        # The machine's own zone: one fact, injected so a test that moves the
        # zone can say so. In production it is the OS's rules.
        self._local_clock = local_clock or LocalClock()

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
                local_clock=self._local_clock,
            )

    async def today(
        self, now: datetime | None = None, *, limit: int = 6
    ) -> list[dict[str, Any]]:
        """Today's rows in the order they happened (oldest first)."""

        moment = _local(now, self._local_clock)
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
                        {"day": _day_of(moment, self._local_clock), "lim": bounded},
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

    async def count_today(self, now: datetime | None = None) -> int:
        """How many rows today has, regardless of any read limit.

        P-187: the card said 「还有 N 条」 computed from the TRUNCATED list it was given
        (Core sends at most four), so a day with ten entries reported "1 more". A
        remainder has to be measured against the total, not against the slice.
        """

        moment = _local(now, self._local_clock)
        async with self._engine.connect() as conn:
            total = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM life_day_events WHERE day = :day"),
                    {"day": _day_of(moment, self._local_clock)},
                )
            ).scalar_one()
        return int(total)

    async def recompute_days(self) -> int:
        """Re-label the day rows after the machine's timezone moved.

        temporal-rituals §5 step 3: recompute the calendar. The ``day``
        column is the LOCAL date the fact happened on, and a zone change
        moves that boundary -- a row written at 07:00 in the old zone can
        belong to the previous day in the new one, so 「她今天」 would show
        the wrong rows (or none at all).

        The instant in ``created_at`` does not move, so the label can be
        recomputed from it: the fact stays exactly as it happened, and the
        day it is filed under follows the person.

        Returns how many rows were re-labelled.
        """

        async with self._engine.begin() as conn:
            rows = (
                await conn.execute(
                    text("SELECT event_id, created_at, day FROM life_day_events")
                )
            ).all()
            moved = 0
            for event_id, created_at, day in rows:
                moment = _as_aware(str(created_at))
                if moment is None:
                    # 这一行的时间戳读不出来，它的 day 标签就停在旧时区上：
                    # 「她今天」会按旧日界算它。留下事件 id 才追得到。
                    logger.warning(
                        "life day: event %s has an unreadable created_at (%r); "
                        "its day label was left as-is",
                        event_id,
                        created_at,
                    )
                    continue
                new_day = _day_of(moment, self._local_clock)
                if new_day == day:
                    continue
                await conn.execute(
                    text("UPDATE life_day_events SET day = :d WHERE event_id = :id"),
                    {"d": new_day, "id": event_id},
                )
                moved += 1
        return moved
