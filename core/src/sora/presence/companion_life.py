"""CompanionLifeStore: her own schedule, availability and evolving interests.

Design: docs/compose/spec/companion-life-slice-20261012.md §1. Two facts the
user can ask about and she can answer from data:

- a workday window plus derived phase (working / overtime / resting /
  off_duty), with explicit overrides that eclipse the derived phase until
  they expire: vacation / sick_leave / personal_leave / busy replace it
  outright, while `workday` says a rest day still counts as a working day
  (the clock then decides) and `overtime` says the day runs past its end;
- interests she accumulates from shared life (strength grows when touched).

The no-body discipline (persona registry) is structural here: the store
holds *availability* states, never bodily sensations. Summary lines use a
presence/availability vocabulary ("在赶工/今天休息"), never feeling words
("发烧/累"), so the persona fences and this store cannot conspire to claim
a body. Overrides are SET, not generated: a sick day is a fact about her
schedule the user (or a future consented proposal from her) records -- Core
never invents its own illness. The schedule exceptions follow the same
rule: a leave, a day worked through a weekend, a late finish -- each is
recorded by the user or from a plan she already committed to, never from a
mood and never at random.

Time handling: phases derive from the LOCAL calendar clock at read time;
an expired override is simply absent from the answer (expiry is a function
of now, not an event to write back).

Reply holds: a phase can name a *hold* -- the busy override, or the hours
outside her workday window. A hold means a message arriving right now is
not answered on the spot but kept and handed over later (runs.flush_deferred).
It is a fact about her schedule, never a choice to ignore someone, and it
stays in the same availability vocabulary: no bodily states, no invented
reasons, no promises about when exactly she is back beyond the schedule she
already has.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.presence.life_day import insert_life_day_event_on
from sora.store.db import ensure_companion_life_tables

logger = logging.getLogger(__name__)

OVERRIDE_KINDS: tuple[str, ...] = (
    "vacation",
    "sick_leave",
    "personal_leave",
    "busy",
    # Schedule exceptions (life-schedule slice): a rest day worked through,
    # or a workday carried past its end. Set exactly like the leaves are.
    "workday",
    "overtime",
)
INTEREST_KINDS: tuple[str, ...] = ("hobby", "work", "taste", "routine")

# Reply holds: while one is in force, a message that arrives is kept and
# handed over later instead of being answered on the spot. Presence facts
# only -- "she is not here right now", never a bodily or emotional excuse.
HOLD_BUSY = "busy"
HOLD_RESTING = "resting"
# Hours after the workday window that still count as "around"; later than
# that the hold lasts until the next workday start.
_DAY_TAIL_MIN = 300

_OVERRIDE_SUMMARIES: dict[str, str] = {
    "vacation": "今天休假",
    "sick_leave": "今天请了病假",
    "personal_leave": "今天请了事假",
    "busy": "这会儿在忙一件定好的事",
    "workday": "今天照常上班",
    "overtime": "今天加班，还没收工",
}

_OVERRIDE_LABELS: dict[str, str] = {
    "vacation": "休假",
    "sick_leave": "病假",
    "personal_leave": "事假",
    "busy": "在忙",
    "workday": "照常上班",
    "overtime": "加班",
}


@dataclass(frozen=True, slots=True)
class LifePhase:
    """Derived availability at one instant; presence vocabulary only."""

    phase: str  # working | overtime | resting | off_duty | <override_kind>
    summary: str
    override: str | None
    override_note: str | None
    override_until: str | None
    # A hold is the answer to "would a message arriving now be answered on
    # the spot?" -- see reply_hold(). hold_until is the moment the hold is
    # expected to lift, or None when nothing about her schedule promises one.
    hold: str | None = None
    hold_until: str | None = None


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


def _next_day_start(now: datetime, start_min: int) -> datetime:
    """The next local instance of HH:MM (today's if still ahead, else tomorrow)."""

    candidate = now.replace(
        hour=start_min // 60, minute=start_min % 60, second=0, microsecond=0
    )
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate


def reply_hold(phase: LifePhase) -> tuple[str, str | None] | None:
    """(reason, until) when a message arriving now should be kept for later.

    ``reason`` is HOLD_BUSY or HOLD_RESTING; ``until`` is when the hold is
    expected to lift, or None when nothing about her schedule promises one.
    """

    if phase.hold is None:
        return None
    return phase.hold, phase.hold_until


class CompanionLifeStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._ensured = False

    async def ensure_schema(self) -> None:
        if self._ensured:
            return
        async with self._engine.begin() as conn:
            await ensure_companion_life_tables(conn)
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
        """Phase at one instant: override (unexpired) > weekend > clock.

        ``workday`` is the one override that does not replace the clock: it
        only says today counts as a working day, so the weekend branch is
        suppressed and working / overtime / resting are derived as usual.
        ``overtime`` replaces the clock but, being a day she is around, has
        no hold.
        """

        row = await self._state_row()
        # ``or`` would be wrong here: midnight parses to 0, and 0 is falsy --
        # a window that starts at 00:00 must not silently become 09:00.
        start_raw = _parse_hhmm(row["workday_start"])
        end_raw = _parse_hhmm(row["workday_end"])
        if start_raw is None or end_raw is None:
            # 存的作息读不出来时会退回 09:00–18:00：界面显示的是库里的原值，
            # 她实际按默认窗口行事，两者不一致，必须说出来。
            logger.warning(
                "companion life: stored workday did not parse (%r - %r); "
                "using the 09:00-18:00 default",
                row["workday_start"],
                row["workday_end"],
            )
        start = start_raw if start_raw is not None else 540
        end = end_raw if end_raw is not None else 1080
        minute = now.hour * 60 + now.minute
        # Outside the window (with its tail) she is not around: a message
        # that arrives then waits for the next workday start. This is the
        # schedule talking, not a judgement about the message.
        night = not (start <= minute < end + _DAY_TAIL_MIN)
        night_until = _next_day_start(now, start).isoformat()
        override = row.get("override_kind")
        until_raw = row.get("override_until")
        workday_exception = False
        if override in OVERRIDE_KINDS:
            until = _parse_iso(str(until_raw)) if until_raw else None
            if until_raw and until is None:
                # 截止时间读不出来会被当成「没有截止」：这个 override 于是永远
                # 有效，而界面显示的是那段看不出来的原文。
                logger.warning(
                    "companion life: stored override deadline did not parse (%r); "
                    "treating the override as open-ended",
                    until_raw,
                )
            if until is not None and until.tzinfo is None and now.tzinfo is not None:
                # A naive stored until (hand-written file) compared against
                # an aware probe: align sides so calendar comparison is true.
                until = until.replace(tzinfo=now.tzinfo)
            if until is None or now <= until:
                if override == "workday":
                    workday_exception = True
                elif override == "overtime":
                    return LifePhase(
                        phase="overtime",
                        summary=_OVERRIDE_SUMMARIES["overtime"],
                        override=override,
                        override_note=row.get("override_note"),
                        override_until=until_raw,
                        hold=None,
                        hold_until=None,
                    )
                else:
                    # Vocabulary-only summary: the note is the setter's own
                    # text (shown in the UI as-is) and is deliberately NOT
                    # folded into the summary -- a note like 重感冒 would make
                    # her *say* a bodily state, which the persona fences
                    # rightly reject.
                    busy = override == "busy"
                    return LifePhase(
                        phase=override,
                        summary=_OVERRIDE_SUMMARIES[override],
                        override=override,
                        override_note=row.get("override_note"),
                        override_until=until_raw,
                        hold=HOLD_BUSY if busy else None,
                        hold_until=until_raw if busy else None,
                    )
        # An expired override reads as absent; nothing to write back.
        hold, hold_until = (HOLD_RESTING, night_until) if night else (None, None)
        # On an exception day the summary is the exception itself, all day:
        # it is the fact the model sees about today, whichever clock phase
        # happens to be running.
        exception_summary = exception_note = exception_until = None
        if workday_exception:
            exception_summary = _OVERRIDE_SUMMARIES["workday"]
            exception_note = row.get("override_note")
            exception_until = until_raw
        if now.weekday() >= 5 and not workday_exception:
            return LifePhase(
                phase="off_duty",
                summary="周末，按自己的节奏来",
                override=None,
                override_note=None,
                override_until=None,
                hold=hold,
                hold_until=hold_until,
            )
        if start <= minute < end:
            phase, summary = "working", "在工作时段里"
        elif end <= minute < end + _DAY_TAIL_MIN:  # up to ~5h past the window
            phase, summary = "overtime", "过了下班点还在收尾"
        else:
            phase, summary = "resting", "休息时段"
        return LifePhase(
            phase=phase,
            summary=exception_summary or summary,
            override="workday" if workday_exception else None,
            override_note=exception_note,
            override_until=exception_until,
            hold=hold,
            hold_until=hold_until,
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
            # P-188: the true count, so a card that shows four can still say how many
            # there really are.
            "interests_total": await self.count_interests(),
        }

    async def set_override(
        self,
        *,
        kind: str,
        note: str | None = None,
        until: datetime | None = None,
        origin: str = "user",
    ) -> dict[str, Any]:
        """Record a schedule exception (leave / busy / workday / overtime).

        ``origin`` records who decided it: the user through the life card, or
        her own committed plan (the schedule-exception producer). The same
        transaction appends a day row, so 「她的一天」 shows the exception
        without anyone re-deriving it later.

        ``until=None`` stays NULL: an exception with no promised end must not
        invent one.
        """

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
            await insert_life_day_event_on(
                conn,
                kind="schedule",
                summary=_OVERRIDE_SUMMARIES[kind],
                origin=origin,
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

    async def count_interests(self) -> int:
        """How many interests she has, regardless of the read limit.

        P-188: the card computed 「还有 N 个」 from the TRUNCATED list it holds (Core
        sends at most 30), so her 31st interest made the card say "27 more" while
        showing four. Same defect class as P-187, one list over.
        """

        await self.ensure_schema()
        async with self._engine.connect() as conn:
            total = (
                await conn.execute(text("SELECT COUNT(*) FROM companion_interests"))
            ).scalar_one()
        return int(total)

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

    async def remove_interest(self, interest_id: str) -> bool:
        """Drop one interest. Returns False when the id is not there.

        P-170: the card could ADD an interest (P-156) and never take one back, so a
        mistyped label stayed on her card forever. A delete answers "did it exist"
        rather than pretending success -- the caller has to say which it was.
        """

        interest_id = interest_id.strip()
        if not interest_id:
            raise ValueError("interest id must be non-empty")
        await self.ensure_schema()
        async with self._engine.begin() as conn:
            result = await conn.execute(
                text("DELETE FROM companion_interests WHERE id = :id"),
                {"id": interest_id},
            )
        return bool(result.rowcount)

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
