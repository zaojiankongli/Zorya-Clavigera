from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.ports.clock import DUE_GRACE, Clock, SystemClock


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _as_datetime(stamp: str | None) -> datetime | None:
    """An ISO stamp as an aware datetime, or None when it is not one."""
    if not stamp:
        return None
    try:
        moment = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment


def _read_promise(stamp: str | None) -> tuple[date, time] | None:
    """The promise a stamp carries: its own local date and wall time-of-day.

    The offset EMBEDDED in the stamp is the zone the promise was made in, so
    a stamp written as 2026-10-24T09:00:00+08:00 is a nine o'clock promise --
    not a one o'clock one, whatever the machine's zone happens to be now. A
    naive stamp carries no offset and therefore no promise: there is nothing
    in it to read.

    This is the shape a stamp has when it was written by a machine that was
    somewhere else. :meth:`TemporalRitualStore._read_promise` adds the one
    case this plain reading gets wrong.
    """
    if not stamp:
        return None
    try:
        moment = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    if moment.tzinfo is None:
        return None
    return moment.date(), moment.time()


# The cadences a ritual may have (temporal-rituals §8: something repeatable
# that both of you agreed on). "week" and "每周" are the same word in two
# scripts, so the store takes both. Anything else is refused: a cadence we do
# not know is not a cadence, and silently treating it as "daily" would bring
# a monthly ritual round every single day.
RITUAL_CADENCES = frozenset({"daily", "weekly", "week", "每周"})


class LocalClock:
    """The person's own wall clock.

    "Every day at nine" is a nine o'clock promise *in their own time*: adding
    a day in UTC moves that hour by an hour twice a year (daylight saving) and
    by whatever the zone shift is, so the promise would quietly drift.

    Python does not hand out a DST-aware tzinfo for the system zone, but
    `astimezone()` knows the machine's own rules, so both conversions go
    through it. A test can hand in its own.
    """

    def to_local(self, moment: datetime) -> datetime:
        """An instant as a naive local wall time."""
        return moment.astimezone().replace(tzinfo=None)

    def to_instant(self, naive: datetime) -> datetime:
        """A naive local wall time as an instant."""
        return naive.astimezone()


class TemporalRitualStore:
    def __init__(
        self,
        engine: AsyncEngine,
        *,
        clock: Clock | None = None,
        local_clock: Any | None = None,
    ) -> None:
        self._engine = engine
        self._clock = clock or SystemClock()
        self._local = local_clock or LocalClock()

    def _now_iso(self) -> str:
        return self._clock.now().isoformat()

    def _local_offset(self, instant: datetime) -> timedelta:
        """The machine's own UTC offset, measured the way the stamp is.

        Measured, not assumed: ``to_instant`` may hand the instant back in
        UTC (a test double may), and the offset is the difference between the
        local wall time and the instant it names.
        """

        naive = self._local.to_local(instant)
        back = self._local.to_instant(naive)
        return naive.replace(tzinfo=UTC) - back.astimezone(UTC)

    def _read_promise(self, stamp: str | None) -> tuple[date, time] | None:
        """The promise a stamp carries, in the machine's current zone.

        A stamp written in a zone with its own offset carries the promise IN
        that offset -- that is the rule since this slice, and the whole point
        of it: the promise has to survive the person moving.

        One shape is different: a stamp that carries **UTC** while the machine
        is **not** on UTC. That is the OLD shape -- the shell sends
        ``toISOString()``, so the hour the person asked for is the machine's
        own local wall time of that instant. Reading it as the UTC wall hour
        instead would move every ritual that already exists to the wrong hour
        (nine o'clock would become one o'clock), so the old reading is kept
        for exactly that case.

        A stamp written since the rule never carries UTC unless the machine is
        on UTC -- and then the two readings are the same thing anyway.
        """

        promise = _read_promise(stamp)
        if promise is None:
            return None
        moment = _as_datetime(stamp)
        if moment is None:
            return None
        if moment.utcoffset() == timedelta(0) and self._local_offset(moment) != timedelta(0):
            # The old shape: the hour asked for is the machine's local wall
            # time of that instant -- which is what the old code read.
            local = self._local.to_local(moment)
            return local.date(), local.time()
        return promise

    def _local_stamp(self, instant: datetime) -> str:
        """An instant as a stamp in the machine's CURRENT local zone.

        The promise lives in the stamp, so the stamp has to say which zone it
        was made in -- otherwise "every day at nine" is read back as whatever
        the machine's zone happens to be when the chain is stepped. The
        instant never changes; only the way it is written down does.
        """
        naive = self._local.to_local(instant)
        back = self._local.to_instant(naive)
        # The local zone's offset at that moment. `to_instant` may hand the
        # instant back in UTC (a test double may), and a UTC-tagged stamp
        # would lose the promise -- so the offset is measured, not assumed.
        offset = self._local_offset(instant)
        if back.utcoffset() == offset:
            return back.isoformat()
        return naive.replace(tzinfo=timezone(offset)).isoformat()

    def _stamp_from_input(self, stamp: str | None) -> str | None:
        """A caller's stamp, written down in the machine's current local zone.

        A naive stamp is a wall clock value -- what a person typing
        '2026-10-24T09:00' means -- so it is read HERE, not as UTC. An aware
        stamp keeps its instant and is only re-written in the local zone.
        """
        if not stamp:
            return None
        try:
            moment = datetime.fromisoformat(stamp)
        except ValueError:
            return None
        if moment.tzinfo is None:
            moment = self._local.to_instant(moment)
        return self._local_stamp(moment)

    def _now_stamp(self) -> str:
        """Now, written down in the machine's current local zone."""
        return self._local_stamp(self._clock.now())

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

    async def create_ritual(
        self,
        *,
        title: str,
        schedule_hint: str = "daily",
        first_at: str | None = None,
    ) -> dict[str, Any]:
        hint = (schedule_hint or "").strip().lower()
        if hint not in RITUAL_CADENCES:
            raise ValueError(f"unknown ritual cadence: {schedule_hint}")
        rid = str(uuid.uuid4())
        now = self._now_iso()
        oid = str(uuid.uuid4())
        # A ritual with no moment is not a ritual yet (temporal-rituals §8:
        # something repeatable that both of you agreed on). The first
        # occurrence is what makes it real -- and it is what she can ask
        # about later.
        # The first moment is written down in the machine's current local
        # zone, so the stamp carries the promise (a naive '09:00' means
        # nine o'clock HERE; a UTC '01:00Z' means the same nine o'clock).
        start = self._stamp_from_input(first_at) or self._next_moment(schedule_hint)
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
            await conn.execute(
                text(
                    """
                    INSERT INTO ritual_occurrences
                        (occurrence_id, ritual_id, scheduled_for, state, note, created_at)
                    VALUES (:oid, :rid, :sf, 'pending', NULL, :ts)
                    """
                ),
                {"oid": oid, "rid": rid, "sf": start, "ts": now},
            )
        return {
            "ritual_id": rid,
            "title": title,
            "schedule_hint": schedule_hint,
            "status": "active",
            "occurrence_id": oid,
            "scheduled_for": start,
        }

    async def _queue_next(
        self, conn: Any, ritual_id: str, scheduled_for: str, hint: str
    ) -> None:
        """The next moment of a ritual, in the same transaction that closed one.

        A ritual is repeatable (temporal-rituals §8), so every way of closing
        an occurrence -- done, skipped, missed -- leaves the next one queued.
        One place does that, so the three ways cannot drift apart.
        """
        await conn.execute(
            text(
                """
                INSERT INTO ritual_occurrences
                    (occurrence_id, ritual_id, scheduled_for, state, note, created_at)
                VALUES (:oid, :rid, :sf, 'pending', NULL, :ts)
                """
            ),
            {
                "oid": str(uuid.uuid4()),
                "rid": ritual_id,
                "sf": self._next_moment(hint, scheduled_for),
                "ts": self._now_iso(),
            },
        )

    def _is_expired(self, stamp: str | None, now: datetime) -> bool:
        """How late is late -- one definition, used by the sweep and the prompt.

        DUE_GRACE is the clock port's single answer to that question. A second
        definition here would let the boot sweep and the prompt disagree
        about the same occurrence, and the person would be told two
        different things about one moment.
        """
        moment = _as_datetime(stamp)
        if moment is None:
            return False
        return now - moment > DUE_GRACE

    def _next_moment(self, schedule_hint: str, after: str | None = None) -> str:
        """When this ritual comes round again, as an ISO stamp.

        A ritual is repeatable (temporal-rituals §8), so every one of them
        has a next one. The app may have been away for days: the next moment
        is then counted from now, so the missed ones do not pile up as a
        debt (§13).
        """
        hint = (schedule_hint or "").strip().lower()
        days = 7 if hint in {"weekly", "week", "每周"} else 1
        now = self._clock.now()
        # The HOUR is the promise. It is read out of the anchor's OWN
        # offset -- the zone the promise was made in -- and not out of the
        # machine's zone now: that is the difference between a promise that
        # follows the person and one that quietly stays where it was.
        promise = self._read_promise(after) if after else None
        if promise is None:
            # No anchor, or one that carries no promise: the promise is the
            # local wall time of now, exactly as it was before.
            local_now = self._local.to_local(now)
            promise = (local_now.date(), local_now.time())
        anchor_date, promised_time = promise
        # The same LOCAL wall time, one step later, placed in the zone the
        # machine is in NOW. Adding a day in UTC would move the hour by an
        # hour twice a year, and by whatever the zone shift is -- the
        # promise would quietly drift.
        naive_next = datetime.combine(anchor_date + timedelta(days=days), promised_time)
        nxt = self._local.to_instant(naive_next)
        # If that still lands in the past (the app was away for days), step
        # forward a day at a time -- keeping the same local hour -- until it is
        # ahead of us. A backlog of missed moments is not a debt
        # (temporal-rituals §13).
        while nxt <= now:
            naive_next = naive_next + timedelta(days=1)
            nxt = self._local.to_instant(naive_next)
        return self._local_stamp(nxt)

    async def schedule_occurrence(self, ritual_id: str, scheduled_for: str | None = None) -> str:
        oid = str(uuid.uuid4())
        # Same rule as the first moment: the stamp carries the local zone
        # it was written in, so the promise can be read back out of it.
        when = self._stamp_from_input(scheduled_for) or self._now_stamp()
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
                    text(
                        "SELECT o.ritual_id, o.scheduled_for, r.schedule_hint "
                        "FROM ritual_occurrences o JOIN rituals r ON r.ritual_id = o.ritual_id "
                        "WHERE o.occurrence_id = :id"
                    ),
                    {"id": occurrence_id},
                )
            ).first()
            if row:
                await conn.execute(
                    text("UPDATE rituals SET last_fired_at = :ts WHERE ritual_id = :r"),
                    {"ts": self._now_iso(), "r": row[0]},
                )
                # Doing one does not end the ritual (temporal-rituals §8): the
                # next one is already on the calendar.
                await self._queue_next(conn, row[0], row[1], row[2])
        return {"occurrence_id": occurrence_id, "state": "completed"}

    async def ritual_overview(self) -> list[dict[str, Any]]:
        """Each active ritual with the state of its most recent occurrence.

        temporal-rituals §8: a ritual is something the two of you agreed to do
        together. The question the prompt has to answer is "is one of ours
        due, and did we miss one" -- so this returns exactly that, and the
        caller decides what to say about it.

        A "missed" occurrence is returned as a fact, not as a debt: §13 lists
        "missing a ritual becomes a relationship penalty" as a failure mode.
        """
        now = self._clock.now()
        async with self._engine.connect() as conn:
            rituals = (
                await conn.execute(
                    text(
                        "SELECT ritual_id, title, schedule_hint FROM rituals "
                        "WHERE status = 'active' ORDER BY created_at ASC"
                    )
                )
            ).all()
            overview: list[dict[str, Any]] = []
            for rid, title, hint in rituals:
                occ = (
                    await conn.execute(
                        text(
                            "SELECT occurrence_id, scheduled_for, state FROM ritual_occurrences "
                            "WHERE ritual_id = :r ORDER BY scheduled_for DESC LIMIT 5"
                        ),
                        {"r": rid},
                    )
                ).all()
                pending = next((o for o in occ if o[2] == "pending"), None)
                done = next((o for o in occ if o[2] == "completed"), None)
                due = False
                if pending is not None and not self._is_expired(pending[1], now):
                    when = _as_datetime(pending[1])
                    due = when is not None and when <= now
                # A miss stays worth asking about until a LATER one is
                # confirmed -- that is the "ask whether to continue" of §15.
                # A pending occurrence that is already past the grace counts
                # as missed too: the boot sweep may simply not have run yet,
                # and it would answer the same way (the same rule, one place).
                missed_at = None
                for o in occ:
                    expired = o[2] == "missed" or (
                        o[2] == "pending" and self._is_expired(o[1], now)
                    )
                    if not expired:
                        continue
                    at = _as_datetime(o[1])
                    if at is not None and (missed_at is None or at > missed_at):
                        missed_at = at
                done_at = _as_datetime(done[1]) if done is not None else None
                unresolved_miss = missed_at is not None and (
                    done_at is None or missed_at > done_at
                )
                overview.append(
                    {
                        "ritual_id": rid,
                        "title": title,
                        "schedule_hint": hint,
                        "occurrence_id": pending[0] if pending is not None else None,
                        "scheduled_for": pending[1] if pending is not None else None,
                        "state": "pending" if pending is not None else "none",
                        "due": due,
                        "missed": unresolved_miss,
                    }
                )
        return overview

    async def paused_ritual_overview(self) -> list[dict[str, Any]]:
        """The ones that were set down, so they can be picked up again.

        ritual_overview lists active rituals only, on purpose: one the person set
        down must stop driving what she asks about (§15). That leaves the row
        invisible -- and then "set it down" is a one-way door, even though the
        store can resume it. This is the other half of the read: the rows, with
        nothing about being due.
        """
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT ritual_id, title, schedule_hint FROM rituals "
                        "WHERE status = 'paused' ORDER BY created_at ASC"
                    )
                )
            ).all()
        return [
            {"ritual_id": rid, "title": title, "schedule_hint": hint}
            for rid, title, hint in rows
        ]

    async def skip_occurrence(self, occurrence_id: str, note: str = "") -> dict[str, Any]:
        """This one is skipped (temporal-rituals §8: a ritual must be skippable).

        Skipping is not failing: the occurrence is closed, the chain
        continues, and nobody is asked about it again. That is the whole
        point of a ritual being skippable -- the alternative is a ritual you
        can only break.
        """
        async with self._engine.begin() as conn:
            res = await conn.execute(
                text(
                    "UPDATE ritual_occurrences SET state = 'skipped', note = :n "
                    "WHERE occurrence_id = :id AND state = 'pending'"
                ),
                {"n": note, "id": occurrence_id},
            )
            if not int(res.rowcount or 0):
                return {"occurrence_id": occurrence_id, "state": "not_pending"}
            row = (
                await conn.execute(
                    text(
                        "SELECT o.ritual_id, o.scheduled_for, r.schedule_hint "
                        "FROM ritual_occurrences o JOIN rituals r ON r.ritual_id = o.ritual_id "
                        "WHERE o.occurrence_id = :id"
                    ),
                    {"id": occurrence_id},
                )
            ).first()
            if row:
                await self._queue_next(conn, row[0], row[1], row[2])
        return {"occurrence_id": occurrence_id, "state": "skipped"}

    async def update_ritual(
        self,
        ritual_id: str,
        *,
        title: str | None = None,
        schedule_hint: str | None = None,
        next_at: str | None = None,
    ) -> dict[str, Any] | None:
        """Change it (temporal-rituals §8: a ritual must be modifiable).

        The moment it comes round can move, and so can its name and how often
        it comes round. Moving the moment moves the OPEN occurrence -- the one
        that is still ahead of you -- rather than rewriting history.
        """
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT title, schedule_hint, status FROM rituals "
                        "WHERE ritual_id = :r"
                    ),
                    {"r": ritual_id},
                )
            ).first()
            if row is None:
                return None
            new_title = row[0] if title is None else title.strip()
            if not new_title:
                # A ritual with no name is not a ritual; refuse rather than
                # write a blank one.
                return None
            new_hint = row[1] if schedule_hint is None else schedule_hint.strip()
            await conn.execute(
                text(
                    "UPDATE rituals SET title = :t, schedule_hint = :h "
                    "WHERE ritual_id = :r"
                ),
                {"t": new_title, "h": new_hint, "r": ritual_id},
            )
            if next_at:
                # The open occurrence is the one still ahead of you; move it.
                # The new moment is written down in the local zone too: the
                # promise is the wall time, and it has to be readable.
                moved = self._stamp_from_input(next_at) or next_at
                await conn.execute(
                    text(
                        "UPDATE ritual_occurrences SET scheduled_for = :sf "
                        "WHERE ritual_id = :r AND state = 'pending'"
                    ),
                    {"sf": moved, "r": ritual_id},
                )
        return {
            "ritual_id": ritual_id,
            "title": new_title,
            "schedule_hint": new_hint,
            "status": row[2],
        }

    async def normalise_pending_stamps(self) -> list[dict[str, Any]]:
        """Write the open chain's stamps down in the machine's current zone.

        The promise lives in the stamp (the offset it was written with), and a
        stamp written before that rule existed carries the offset of wherever
        the machine was then -- which for the shell's ``toISOString()`` is UTC.
        A UTC stamp reads back as the UTC wall hour, so a nine o'clock promise
        would be read as one o'clock, and the chain would step to the wrong
        hour exactly once before it corrected itself.

        The INSTANT never changes: only the way it is written down does. A
        stamp that already carries the local offset comes back byte-identical,
        so this is a no-op on a healthy database and a repair on an old one --
        and the rows it did rewrite are reported, so the repair is visible
        rather than silent.
        """

        changed: list[dict[str, Any]] = []
        async with self._engine.begin() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT o.occurrence_id, o.ritual_id, o.scheduled_for "
                        "FROM ritual_occurrences o "
                        "JOIN rituals r ON r.ritual_id = o.ritual_id "
                        "WHERE o.state = 'pending' AND r.status = 'active'"
                    )
                )
            ).all()
            for oid, rid, stamp in rows:
                moment = _as_datetime(str(stamp))
                if moment is None:
                    continue
                if moment.utcoffset() != timedelta(0):
                    # It carries a promise of its own (the zone it was made
                    # in). Rewriting that would move the promise -- the very
                    # thing this slice is about.
                    continue
                if self._local_offset(moment) == timedelta(0):
                    # The machine is on UTC as well: the two readings are the
                    # same thing, so there is nothing to repair.
                    continue
                normalised = self._local_stamp(moment)
                if normalised == stamp:
                    continue
                await conn.execute(
                    text(
                        "UPDATE ritual_occurrences SET scheduled_for = :sf "
                        "WHERE occurrence_id = :id"
                    ),
                    {"sf": normalised, "id": oid},
                )
                changed.append(
                    {
                        "ritual_id": rid,
                        "occurrence_id": oid,
                        "from": stamp,
                        "to": normalised,
                    }
                )
        return changed

    async def reanchor_pending(self) -> list[dict[str, Any]]:
        """Re-anchor the OPEN occurrence to where the person is NOW.

        A chain that was written in another zone is still anchored to THAT
        zone's hour: the promise is read out of the stamp in the zone it was
        made in, and the machine's own zone says nothing about it. This is
        the operation that re-anchors it to where the person is now -- nine
        o'clock stays nine o'clock, in the new zone.

        The promise is read from the stamp's OWN offset, then built in the
        CURRENT zone -- the same wall hour -- and stepped forward a day at a
        time until it is in the future (a backlog of missed moments is not a
        debt, temporal-rituals §13).

        It is safe to call when nothing changed: the promise then already
        lands on the same instant, nothing moves, and the list comes back
        empty. Nothing is written at all in that case -- not even the same
        stamp twice.

        Call the miss sweep (reconcile_missed) FIRST: an occurrence that is
        already overdue is stepped forward into the future here, and a miss
        that has not been recorded yet would be lost.
        """
        now = self._clock.now()
        moved: list[dict[str, Any]] = []
        async with self._engine.begin() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT o.occurrence_id, o.ritual_id, o.scheduled_for "
                        "FROM ritual_occurrences o JOIN rituals r ON r.ritual_id = o.ritual_id "
                        "WHERE o.state = 'pending' AND r.status = 'active'"
                    )
                )
            ).all()
            for oid, rid, stamp in rows:
                promise = self._read_promise(stamp)
                if promise is None:
                    # A stamp that carries no promise (naive, or unreadable)
                    # has no hour to keep: leave it alone.
                    continue
                promise_date, promised_time = promise
                naive = datetime.combine(promise_date, promised_time)
                nxt = self._local.to_instant(naive)
                before = _as_datetime(stamp)
                if before is not None and nxt == before:
                    # The promise already lands where it is: the zone did
                    # not move, and the occurrence is not touched at all.
                    continue
                # The zone moved: the same wall hour in the new zone, and
                # forward until it is in the future.
                while nxt <= now:
                    naive = naive + timedelta(days=1)
                    nxt = self._local.to_instant(naive)
                after_stamp = self._local_stamp(nxt)
                await conn.execute(
                    text(
                        "UPDATE ritual_occurrences SET scheduled_for = :sf "
                        "WHERE occurrence_id = :id"
                    ),
                    {"sf": after_stamp, "id": oid},
                )
                moved.append(
                    {
                        "ritual_id": rid,
                        "occurrence_id": oid,
                        "from": stamp,
                        "to": after_stamp,
                    }
                )
        return moved

    async def set_ritual_paused(self, ritual_id: str, paused: bool) -> bool:
        """Pause it, or pick it up again (temporal-rituals §8: pausable).

        A paused ritual is not an active one, so it leaves the prompt and the
        list -- the person is not asked about something they set down.
        """
        async with self._engine.begin() as conn:
            res = await conn.execute(
                text(
                    "UPDATE rituals SET status = :s WHERE ritual_id = :id"
                ),
                {"s": "paused" if paused else "active", "id": ritual_id},
            )
            if not int(res.rowcount or 0):
                return False
            if not paused:
                # Picking it up again needs an open occurrence, or there is
                # nothing to be asked about and nothing to confirm.
                row = (
                    await conn.execute(
                        text(
                            "SELECT occurrence_id FROM ritual_occurrences "
                            "WHERE ritual_id = :r AND state = 'pending' LIMIT 1"
                        ),
                        {"r": ritual_id},
                    )
                ).first()
                if row is None:
                    hint = (
                        await conn.execute(
                            text("SELECT schedule_hint FROM rituals WHERE ritual_id = :r"),
                            {"r": ritual_id},
                        )
                    ).first()
                    await self._queue_next(
                        conn,
                        ritual_id,
                        self._now_stamp(),
                        hint[0] if hint else "daily",
                    )
        return True

    async def skip_current(self, ritual_id: str, note: str = "") -> dict[str, Any]:
        """Skip the occurrence that is open right now."""
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT occurrence_id FROM ritual_occurrences "
                        "WHERE ritual_id = :r AND state = 'pending' "
                        "ORDER BY scheduled_for DESC LIMIT 1"
                    ),
                    {"r": ritual_id},
                )
            ).first()
        if row is None:
            return {"occurrence_id": "", "state": "none"}
        return await self.skip_occurrence(row[0], note=note)

    async def confirm_current(self, ritual_id: str, note: str = "") -> dict[str, Any]:
        """Confirm the occurrence that is open right now.

        The person says "it happened" -- they should not have to name which
        occurrence, because they are talking about the one in front of them.
        """
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT occurrence_id FROM ritual_occurrences "
                        "WHERE ritual_id = :r AND state = 'pending' "
                        "ORDER BY scheduled_for DESC LIMIT 1"
                    ),
                    {"r": ritual_id},
                )
            ).first()
        if row is None:
            return {"occurrence_id": "", "state": "none"}
        return await self.confirm_occurrence(row[0], note=note)

    async def reconcile_missed(self, *, grace: timedelta | None = None) -> list[dict[str, Any]]:
        """Startup: pending past occurrences → missed. No relationship penalty.

        "Past" means past the port's DUE_GRACE, not past the second: a
        commitment you still have a day to keep is due, not missed.
        """
        now = self._clock.now()
        limit = DUE_GRACE if grace is None else grace
        missed: list[dict[str, Any]] = []
        async with self._engine.begin() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT o.occurrence_id, o.ritual_id, o.scheduled_for, r.schedule_hint "
                        "FROM ritual_occurrences o JOIN rituals r ON r.ritual_id = o.ritual_id "
                        "WHERE o.state = 'pending'"
                    )
                )
            ).all()
            for oid, rid, sf, hint in rows:
                sched = _as_datetime(sf)
                if sched is None:
                    continue
                if now - sched > limit:
                    await conn.execute(
                        text(
                            "UPDATE ritual_occurrences SET state = 'missed' "
                            "WHERE occurrence_id = :id"
                        ),
                        {"id": oid},
                    )
                    # Missing one does not end the ritual either (§8/§13), and
                    # the next moment is counted from now -- so being away for
                    # days does not build a backlog of missed moments.
                    await self._queue_next(conn, rid, sf, hint)
                    missed.append(
                        {
                            "occurrence_id": oid,
                            "ritual_id": rid,
                            "scheduled_for": sf,
                            "state": "missed",
                        }
                    )
        return missed

    async def open_session(self, at: str | None = None) -> str:
        """Mark the start of a run (temporal-rituals §5: the operational gap).

        The intervals ARE the real running experience (ADR §5): one row per
        session, and the space between two sessions is the absence.
        """
        start = at or self._now_iso()
        iid = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO experienced_intervals
                        (interval_id, started_at, ended_at, reason)
                    VALUES (:id, :s, NULL, 'session')
                    """
                ),
                {"id": iid, "s": start},
            )
        return iid

    async def close_session(self, at: str | None = None) -> bool:
        """Close the open session row, so the next boot can measure the gap.

        Without this the gap would be measured from the previous START, which
        counts the time she was running as time you were away.
        """
        end = at or self._now_iso()
        async with self._engine.begin() as conn:
            res = await conn.execute(
                text(
                    "UPDATE experienced_intervals SET ended_at = :e "
                    "WHERE ended_at IS NULL AND reason = 'session'"
                ),
                {"e": end},
            )
        return int(res.rowcount or 0) > 0

    async def record_absence(self) -> dict[str, Any] | None:
        """The gap since the last session -- how long the app was not running.

        temporal-rituals §5: compute the operational gap. §6: an absence is a
        fact with a length; the length changes how rich the reunion is, not
        how close the two of you are.

        The first run has no previous session, so there is no absence yet.
        """
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT started_at, ended_at FROM experienced_intervals "
                        "WHERE reason = 'session' AND ended_at IS NOT NULL "
                        "ORDER BY ended_at DESC LIMIT 1"
                    )
                )
            ).first()
        if row is None:
            return None
        ended = _as_datetime(row[1])
        if ended is None:
            return None
        # The absence is the space BETWEEN two runs: from when the app stopped
        # to now. Measuring from when it started would count the time she was
        # running as time you were away.
        now = self._clock.now()
        seconds = max(0.0, (now - ended).total_seconds())
        await self.record_offline_interval(
            started_at=ended.isoformat(),
            ended_at=now.isoformat(),
            reason="offline",
        )
        return {
            "started_at": ended.isoformat(),
            "ended_at": now.isoformat(),
            "seconds": seconds,
        }

    async def latest_absence(self) -> dict[str, Any] | None:
        """The most recent gap, and how long ago it ended.

        The reunion is a moment (temporal-rituals §6), not a state she
        repeats: a gap that ended long ago has already been said.
        """
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT started_at, ended_at FROM experienced_intervals "
                        "WHERE reason = 'offline' AND ended_at IS NOT NULL "
                        "ORDER BY ended_at DESC LIMIT 1"
                    )
                )
            ).first()
            session = (
                await conn.execute(
                    text(
                        "SELECT started_at FROM experienced_intervals "
                        "WHERE reason = 'session' AND ended_at IS NULL "
                        "ORDER BY started_at DESC LIMIT 1"
                    )
                )
            ).first()
        if row is None:
            return None
        started = _as_datetime(row[0])
        ended = _as_datetime(row[1])
        if started is None or ended is None:
            return None
        # The reunion is a moment: it is said in the first stretch after the
        # app came back, not every turn afterwards.
        since_boot = None
        if session is not None:
            opened = _as_datetime(session[0])
            if opened is not None:
                since_boot = max(0.0, (self._clock.now() - opened).total_seconds())
        return {
            "started_at": started.isoformat(),
            "ended_at": ended.isoformat(),
            "seconds": max(0.0, (ended - started).total_seconds()),
            "since_boot": since_boot,
        }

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
