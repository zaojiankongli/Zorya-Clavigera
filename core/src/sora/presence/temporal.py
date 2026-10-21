from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.ports.clock import Clock, SystemClock


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class TemporalRitualStore:
    def __init__(self, engine: AsyncEngine, *, clock: Clock | None = None) -> None:
        self._engine = engine
        self._clock = clock or SystemClock()

    def _now_iso(self) -> str:
        return self._clock.now().isoformat()

    async def record_landmark(
        self, *, label: str, kind: str = "milestone", source: str = "user"
    ) -> dict[str, Any]:
        lid = str(uuid.uuid4())
        ts = self._now_iso()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO temporal_landmarks
                        (landmark_id, label, kind, occurred_at, source)
                    VALUES (:id, :l, :k, :ts, :s)
                    """
                ),
                {"id": lid, "l": label.strip(), "k": kind, "ts": ts, "s": source},
            )
        return {"landmark_id": lid, "label": label, "kind": kind, "occurred_at": ts}

    async def list_landmarks(self, limit: int = 10) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT landmark_id, label, kind, occurred_at FROM temporal_landmarks "
                        "ORDER BY occurred_at DESC LIMIT :lim"
                    ),
                    {"lim": limit},
                )
            ).all()
        return [
            {
                "landmark_id": r[0],
                "label": r[1],
                "kind": r[2],
                "occurred_at": r[3],
            }
            for r in rows
        ]

    async def remove_landmark(self, landmark_id: str) -> bool:
        """Take one back: the row goes away, so nobody can reach it any more.

        A landmark is something the person recorded (temporal-rituals §7). If
        it was a mistake, or it should not be there, it has to leave -- and
        because the prompt reads the same rows, leaving the table also takes
        it out of what she can say.

        This is a real delete, not a soft flag: the table has no status
        column, and "take it back" has to mean "it is gone" rather than
        "it is hidden somewhere the person cannot reach".
        """
        async with self._engine.begin() as conn:
            res = await conn.execute(
                text("DELETE FROM temporal_landmarks WHERE landmark_id = :id"),
                {"id": landmark_id},
            )
        return int(res.rowcount or 0) > 0

    async def create_ritual(self, *, title: str, schedule_hint: str = "daily") -> dict[str, Any]:
        rid = str(uuid.uuid4())
        now = self._now_iso()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO rituals
                        (ritual_id, title, schedule_hint, status, last_fired_at,
                         requires_confirmation, created_at)
                    VALUES (:id, :t, :h, 'active', NULL, 1, :ts)
                    """
                ),
                {"id": rid, "t": title.strip(), "h": schedule_hint, "ts": now},
            )
        return {
            "ritual_id": rid,
            "title": title,
            "schedule_hint": schedule_hint,
            "status": "active",
        }

    async def schedule_occurrence(self, ritual_id: str, scheduled_for: str | None = None) -> str:
        oid = str(uuid.uuid4())
        when = scheduled_for or self._now_iso()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO ritual_occurrences
                        (occurrence_id, ritual_id, scheduled_for, state, note, created_at)
                    VALUES (:oid, :rid, :sf, 'pending', NULL, :ts)
                    """
                ),
                {"oid": oid, "rid": ritual_id, "sf": when, "ts": self._now_iso()},
            )
        return oid

    async def confirm_occurrence(self, occurrence_id: str, note: str = "") -> dict[str, Any]:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE ritual_occurrences SET state = 'completed', note = :n "
                    "WHERE occurrence_id = :id AND state = 'pending'"
                ),
                {"n": note, "id": occurrence_id},
            )
            row = (
                await conn.execute(
                    text("SELECT ritual_id FROM ritual_occurrences WHERE occurrence_id = :id"),
                    {"id": occurrence_id},
                )
            ).first()
            if row:
                await conn.execute(
                    text("UPDATE rituals SET last_fired_at = :ts WHERE ritual_id = :r"),
                    {"ts": self._now_iso(), "r": row[0]},
                )
        return {"occurrence_id": occurrence_id, "state": "completed"}

    async def reconcile_missed(self, *, grace_minutes: int = 0) -> list[dict[str, Any]]:
        """Startup: pending past occurrences → missed. No relationship penalty."""
        now = self._clock.now()
        missed: list[dict[str, Any]] = []
        async with self._engine.begin() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT occurrence_id, ritual_id, scheduled_for FROM ritual_occurrences "
                        "WHERE state = 'pending'"
                    )
                )
            ).all()
            for oid, rid, sf in rows:
                try:
                    sched = datetime.fromisoformat(sf)
                except ValueError:
                    continue
                if sched.tzinfo is None:
                    sched = sched.replace(tzinfo=UTC)
                if sched + timedelta(minutes=grace_minutes) < now:
                    await conn.execute(
                        text(
                            "UPDATE ritual_occurrences SET state = 'missed' "
                            "WHERE occurrence_id = :id"
                        ),
                        {"id": oid},
                    )
                    missed.append(
                        {
                            "occurrence_id": oid,
                            "ritual_id": rid,
                            "scheduled_for": sf,
                            "state": "missed",
                        }
                    )
        return missed

    async def record_offline_interval(
        self, started_at: str, ended_at: str | None = None, reason: str = "offline"
    ) -> str:
        iid = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO experienced_intervals
                        (interval_id, started_at, ended_at, reason)
                    VALUES (:id, :s, :e, :r)
                    """
                ),
                {"id": iid, "s": started_at, "e": ended_at or self._now_iso(), "r": reason},
            )
        return iid
