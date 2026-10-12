"""CompanionLifeStore: her own schedule, availability and evolving interests.

Design: docs/compose/spec/companion-life-slice-20261012.md §1. Two facts the
user can ask about and she can answer from data:

- a workday window plus derived phase (working / overtime / resting /
  off_duty), with explicit overrides (vacation / sick_leave / personal_leave
  / busy) that eclipse the derived phase until they expire;
- interests she accumulates from shared life (strength grows when touched).

The no-body discipline (persona registry) is structural here: the store
holds *availability* states, never bodily sensations. Summary lines use a
presence/availability vocabulary ("在赶工/今天休息"), never feeling words
("发烧/累"), so the persona fences and this store cannot conspire to claim
a body. Overrides are SET, not generated: a sick day is a fact about her
schedule the user (or a future consented proposal from her) records -- Core
never invents its own illness.

Time handling: phases derive from the LOCAL calendar clock at read time;
an expired override is simply absent from the answer (expiry is a function
of now, not an event to write back).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.store.db import register_tables as _register_tables

OVERRIDE_KINDS: tuple[str, ...] = (
    "vacation",
    "sick_leave",
    "personal_leave",
    "busy",
)
INTEREST_KINDS: tuple[str, ...] = ("hobby", "work", "taste", "routine")

_OVERRIDE_SUMMARIES: dict[str, str] = {
    "vacation": "今天休假",
    "sick_leave": "今天请了病假",
    "personal_leave": "今天请了事假",
    "busy": "这会儿在忙一件定好的事",
}

_OVERRIDE_LABELS: dict[str, str] = {
    "vacation": "休假",
    "sick_leave": "病假",
    "personal_leave": "事假",
    "busy": "在忙",
}


@dataclass(frozen=True, slots=True)
class LifePhase:
    """Derived availability at one instant; presence vocabulary only."""

    phase: str  # working | overtime | resting | off_duty | <override_kind>
    summary: str
    override: str | None
    override_note: str | None
    override_until: str | None


def _parse_hhmm(value: str) -> int | None:
    parts = value.strip().split(":")
    if len(parts) != 2:
        return None
    try:
        hour, minute = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour * 60 + minute


def _parse_iso(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _local_now() -> datetime:
    """Local wall clock, timezone-aware (phases follow the local calendar)."""
    return datetime.now().astimezone()


# §A5 single-source DDL: ensure_schema (in-process) and migration 0042
# (pre-existing databases) execute the same registered literals, so the
# two tracks cannot drift.
_register_tables(
    "0042_companion_life",
    (
        (
            "companion_life_state",
            """
            CREATE TABLE IF NOT EXISTS companion_life_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                workday_start TEXT NOT NULL DEFAULT '09:00',
                workday_end TEXT NOT NULL DEFAULT '18:00',
                override_kind TEXT,
                override_note TEXT,
                override_until TEXT,
                updated_at TEXT NOT NULL
            )
            """,
        ),
        (
            "companion_interests",
            """
            CREATE TABLE IF NOT EXISTS companion_interests (
                id TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                kind TEXT NOT NULL,
                note TEXT,
                strength INTEGER NOT NULL DEFAULT 0,
                last_touched_at TEXT,
                created_at TEXT NOT NULL
            )
            """,
        ),
    ),
)


class CompanionLifeStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._ensured = False

    async def ensure_schema(self) -> None:
        if self._ensured:
            return
        # Plain literal DDL, same text as migration 0042 (the table
        # registry records it for the consistency test; execution inlines
        # literals -- no runtime value ever reaches these statements).
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS companion_life_state (
                        id INTEGER PRIMARY KEY CHECK (id = 1),
                        workday_start TEXT NOT NULL DEFAULT '09:00',
                        workday_end TEXT NOT NULL DEFAULT '18:00',
                        override_kind TEXT,
                        override_note TEXT,
                        override_until TEXT,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
            )
            await conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS companion_interests (
                        id TEXT PRIMARY KEY,
                        label TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        note TEXT,
                        strength INTEGER NOT NULL DEFAULT 0,
                        last_touched_at TEXT,
                        created_at TEXT NOT NULL
                    )
                    """
                )
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO companion_life_state
                        (id, workday_start, workday_end, updated_at)
                    VALUES (1, '09:00', '18:00', :ts)
                    ON CONFLICT(id) DO NOTHING
                    """
                ),
                {"ts": datetime.now().isoformat()},
            )
        self._ensured = True

    async def _state_row(self) -> dict[str, Any]:
        await self.ensure_schema()
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT workday_start, workday_end, override_kind,
                               override_note, override_until
                        FROM companion_life_state WHERE id = 1
                        """
                    )
                )
            ).first()
        if row is None:  # pragma: no cover - ensure_schema inserts it
            return {
                "workday_start": "09:00",
                "workday_end": "18:00",
                "override_kind": None,
                "override_note": None,
                "override_until": None,
            }
        return {
            "workday_start": row[0],
            "workday_end": row[1],
            "override_kind": row[2],
            "override_note": row[3],
            "override_until": row[4],
        }

    async def derive_life_state(self, now: datetime) -> LifePhase:
        """Phase at one instant: override (unexpired) > weekend > clock."""

        row = await self._state_row()
        override = row.get("override_kind")
        until_raw = row.get("override_until")
        if override in OVERRIDE_KINDS:
            until = _parse_iso(str(until_raw)) if until_raw else None
            if until is not None and until.tzinfo is None and now.tzinfo is not None:
                # A naive stored until (hand-written file) compared against
                # an aware probe: align sides so calendar comparison is true.
                until = until.replace(tzinfo=now.tzinfo)
            if until is None or now <= until:
                # Vocabulary-only summary: the note is the setter's own text
                # (shown in the UI as-is) and is deliberately NOT folded into
                # the summary -- a note like 重感冒 would make her *say* a
                # bodily state, which the persona fences rightly reject.
                return LifePhase(
                    phase=override,
                    summary=_OVERRIDE_SUMMARIES[override],
                    override=override,
                    override_note=row.get("override_note"),
                    override_until=until_raw,
                )
        # An expired override reads as absent; nothing to write back.
        start = _parse_hhmm(row["workday_start"]) or 540
        end = _parse_hhmm(row["workday_end"]) or 1080
        minute = now.hour * 60 + now.minute
        if now.weekday() >= 5:
            return LifePhase(
                phase="off_duty",
                summary="周末，按自己的节奏来",
                override=None,
                override_note=None,
                override_until=None,
            )
        if start <= minute < end:
            phase, summary = "working", "在工作时段里"
        elif end <= minute < end + 300:  # up to ~5h past the window
            phase, summary = "overtime", "过了下班点还在收尾"
        else:
            phase, summary = "resting", "休息时段"
        return LifePhase(
            phase=phase,
            summary=summary,
            override=None,
            override_note=None,
            override_until=None,
        )

    async def status(self, now: datetime) -> dict[str, Any]:
        """One payload for life.status IPC: phase + schedule + interests."""

        phase = await self.derive_life_state(now)
        row = await self._state_row()
        interests = await self.list_interests()
        return {
            "phase": phase.phase,
            "summary": phase.summary,
            "override": _OVERRIDE_LABELS.get(phase.override) if phase.override else None,
            "override_until": phase.override_until,
            "workday": {
                "start": row["workday_start"],
                "end": row["workday_end"],
            },
            "interests": interests,
        }

    async def set_override(
        self,
        *,
        kind: str,
        note: str | None = None,
        until: datetime | None = None,
    ) -> dict[str, Any]:
        if kind not in OVERRIDE_KINDS:
            raise ValueError(f"unknown override kind: {kind}")
        await self.ensure_schema()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE companion_life_state
                    SET override_kind = :k, override_note = :n,
                        override_until = :u, updated_at = :ts
                    WHERE id = 1
                    """
                ),
                {
                    "k": kind,
                    "n": (note or "").strip() or None,
                    "u": until.isoformat() if until else None,
                    "ts": datetime.now().isoformat(),
                },
            )
        return await self.status(_local_now())

    async def clear_override(self) -> dict[str, Any]:
        await self.ensure_schema()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE companion_life_state
                    SET override_kind = NULL, override_note = NULL,
                        override_until = NULL, updated_at = :ts
                    WHERE id = 1
                    """
                ),
                {"ts": datetime.now().isoformat()},
            )
        return await self.status(_local_now())

    async def set_workday(self, *, start: str, end: str) -> dict[str, Any]:
        if _parse_hhmm(start) is None or _parse_hhmm(end) is None:
            raise ValueError("workday times must be HH:MM")
        await self.ensure_schema()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE companion_life_state
                    SET workday_start = :s, workday_end = :e, updated_at = :ts
                    WHERE id = 1
                    """
                ),
                {"s": start, "e": end, "ts": datetime.now().isoformat()},
            )
        return await self.status(_local_now())

    async def list_interests(self) -> list[dict[str, Any]]:
        await self.ensure_schema()
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT id, label, kind, note, strength,
                               last_touched_at, created_at
                        FROM companion_interests
                        ORDER BY strength DESC, created_at ASC
                        LIMIT 30
                        """
                    )
                )
            ).all()
        return [
            {
                "id": r[0],
                "label": r[1],
                "kind": r[2],
                "note": r[3],
                "strength": int(r[4] or 0),
                "last_touched_at": r[5],
            }
            for r in rows
        ]

    async def add_interest(
        self, *, label: str, kind: str, note: str | None = None
    ) -> dict[str, Any]:
        label = label.strip()
        if not label:
            raise ValueError("interest label must be non-empty")
        if kind not in INTEREST_KINDS:
            raise ValueError(f"unknown interest kind: {kind}")
        await self.ensure_schema()
        now = datetime.now().isoformat()
        interest_id = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO companion_interests
                        (id, label, kind, note, strength, last_touched_at, created_at)
                    VALUES (:id, :label, :kind, :note, 1, :ts, :ts)
                    """
                ),
                {
                    "id": interest_id,
                    "label": label,
                    "kind": kind,
                    "note": (note or "").strip() or None,
                    "ts": now,
                },
            )
        return {"id": interest_id, "label": label, "kind": kind}

    async def touch_interest(self, *, label: str) -> dict[str, Any] | None:
        """Shared life: a topic touched grows her stake in it (+1 strength)."""

        label = label.strip()
        if not label:
            return None
        await self.ensure_schema()
        now = datetime.now().isoformat()
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT id FROM companion_interests
                        WHERE label = :label COLLATE NOCASE
                        LIMIT 1
                        """
                    ),
                    {"label": label},
                )
            ).first()
            if row is None:
                return None
            await conn.execute(
                text(
                    """
                    UPDATE companion_interests
                    SET strength = MIN(strength + 1, 100), last_touched_at = :ts
                    WHERE id = :id
                    """
                ),
                {"id": row[0], "ts": now},
            )
            return {"id": row[0], "label": label}
