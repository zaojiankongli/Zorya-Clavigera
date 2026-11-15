"""Clock and timezone change detection (temporal-rituals §5 step 2).

temporal-rituals §5, the recovery flow:

    1. compute the operational gap
    2. **detect a system clock / timezone change**
    3. recompute the virtual schedule, energy and calendar
    ...

and §13 lists "a timezone change is recorded as a long absence" as a failure
mode, while §15 asks that "switching timezone does not make it look like the
user left".

This module is step 2 and nothing else: it notices that the machine's own
clock or timezone moved, and says what moved. What to DO about it lives in
sora.application.clock_recovery (step 3), because that is where the schedule,
the energy and the calendar live.

Two different things can move, and they are not the same thing:

* **The timezone** moved -- the person is somewhere else now. This one is
  detectable across a restart, because the machine's UTC offset and its zone
  name are facts that outlive the process. It is also the one that matters:
  a chain of promises written in the old zone is still anchored to that
  zone's hour.
* **The clock itself** jumped -- somebody set the time, or the machine
  corrected it. The only independent reference for "how much real time
  passed" is the monotonic clock, and **the monotonic clock does not survive
  a restart**. So a jump is detectable while the process runs and NOT
  detectable across one. That is not a gap in this code; it is a property of
  the machine: with the process gone, the system clock is the only authority
  there is. The boundary is written down rather than papered over.

A daylight-saving change is a third thing again: the same zone, a different
offset. The promise's wall clock is untouched by it (that is what P-85 pinned),
so it is reported but nothing has to be recomputed because of it.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.ports.clock import Clock, SystemClock

logger = logging.getLogger(__name__)

#: app_meta key holding the last observation. app_meta is a key/value table
#: that already exists (migration 0001), so this adds no table and no DDL.
CLOCK_OBSERVATION_KEY = "clock_observation"

#: How far the wall clock may drift from the monotonic reference before it
#: counts as a jump (seconds). Ordinary scheduling jitter is not a change;
#: a person setting the clock is.
CLOCK_DRIFT_TOLERANCE_S = 2.0

#: The person is in a different zone now.
CHANGE_ZONE = "zone"
#: The same zone, a different offset: daylight saving.
CHANGE_DST = "dst"
#: The wall clock itself jumped.
CHANGE_CLOCK = "clock"


@dataclass(frozen=True, slots=True)
class ZoneFacts:
    """What the machine's own timezone looked like at one moment."""

    offset_seconds: int
    identity: str


@dataclass(frozen=True, slots=True)
class ClockObservation:
    """One reading of the machine's clock and timezone.

    ``monotonic`` is the process-local monotonic reading that belongs with
    this observation. It is None for an observation that came back from disk:
    the monotonic clock does not survive a restart, so a stored one would be
    a lie dressed up as evidence.
    """

    utc: datetime
    zone: ZoneFacts
    monotonic: float | None = None

    def to_json(self) -> str:
        return json.dumps(
            {
                "utc": self.utc.isoformat(),
                "offset_seconds": self.zone.offset_seconds,
                "identity": self.zone.identity,
            },
            ensure_ascii=False,
            sort_keys=True,
        )

    @classmethod
    def from_json(cls, raw: str) -> ClockObservation | None:
        """An observation read back from disk, or None when it is not one."""
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            logger.warning(
                "clock watch: stored observation is not readable JSON; "
                "zone-change detection skipped for this boot",
                exc_info=True,
            )
            return None
        if not isinstance(payload, dict):
            return None
        try:
            utc = datetime.fromisoformat(str(payload["utc"]))
            offset = int(payload["offset_seconds"])
            identity = str(payload["identity"])
        except (KeyError, TypeError, ValueError):
            logger.warning(
                "clock watch: stored observation is missing fields; "
                "zone-change detection skipped for this boot",
                exc_info=True,
            )
            return None
        if utc.tzinfo is None:
            utc = utc.replace(tzinfo=UTC)
        return cls(
            utc=utc,
            zone=ZoneFacts(offset_seconds=offset, identity=identity),
            # A stored observation has no monotonic reading: the process that
            # took it is gone, and its monotonic clock with it.
            monotonic=None,
        )


@dataclass(frozen=True, slots=True)
class ClockChange:
    """Something in the machine's clock moved."""

    kind: str
    before: ClockObservation
    after: ClockObservation
    #: How far the wall clock is from the monotonic reference (seconds). Only
    #: meaningful for CHANGE_CLOCK.
    drift_seconds: float = 0.0


class ZoneProbe(Protocol):
    """The machine's own timezone rules -- the OS's, in production."""

    def facts(self, moment: datetime) -> ZoneFacts: ...


class SystemZone:
    """The default probe: the operating system's own rules.

    ``time.tzname`` names the ZONE and it does not move when daylight saving
    starts: the same zone keeps its names and only its offset changes. That
    difference is what tells "the person is somewhere else" from "the clocks
    went forward an hour".

    The boundary: two different zones can share a name on some platforms, and
    a move between two zones with the same name AND the same offset cannot be
    told apart from not having moved at all. The operating system is the only
    authority on which zone this is; Python has no portable way to ask for the
    IANA key of the *system* zone.
    """

    def facts(self, moment: datetime) -> ZoneFacts:
        local = moment.astimezone()
        offset = local.utcoffset() or timedelta(0)
        return ZoneFacts(
            offset_seconds=int(offset.total_seconds()),
            identity="|".join(time.tzname),
        )


class ClockWatch:
    """Notice that the machine's clock or timezone moved (temporal-rituals §5).

    The zone observation is kept in ``app_meta`` so it survives a restart --
    that is what makes "the person flew to another continent while the app was
    closed" detectable at all. The monotonic reference is deliberately NOT
    persisted: it cannot be, and a persisted one would compare two different
    boots and call the difference a clock change.
    """

    def __init__(
        self,
        engine: AsyncEngine,
        *,
        clock: Clock | None = None,
        zone: ZoneProbe | None = None,
        monotonic: Any | None = None,
    ) -> None:
        self._engine = engine
        self._clock = clock or SystemClock()
        self._zone = zone or SystemZone()
        self._monotonic = monotonic or time.monotonic
        self._last: ClockObservation | None = None

    def observe(self) -> ClockObservation:
        """One reading of the clock and the zone, right now."""
        now = self._clock.now()
        return ClockObservation(
            utc=now,
            zone=self._zone.facts(now),
            monotonic=float(self._monotonic()),
        )

    async def state(self) -> dict[str, Any]:
        """What the clock and the zone look like now, and what was last seen.

        A read, not a detection: it does not change anything and does not
        write. The diagnostic surface quotes it so the machine's own clock is
        a fact somebody can look at.
        """

        current = self.observe()
        previous = self._last if self._last is not None else await self._load()
        return {
            "now": current.utc.isoformat(),
            "offset_seconds": current.zone.offset_seconds,
            "identity": current.zone.identity,
            "previous": (
                None
                if previous is None
                else {
                    "utc": previous.utc.isoformat(),
                    "offset_seconds": previous.zone.offset_seconds,
                    "identity": previous.zone.identity,
                }
            ),
        }

    async def detect(self) -> list[ClockChange]:
        """Everything that moved since the last reading.

        The reading is taken and stored first, so the next call compares
        against THIS moment rather than an older one. An empty list means
        nothing moved -- which is the normal case and must stay cheap.
        """
        after = self.observe()
        before = self._last if self._last is not None else await self._load()
        self._last = after
        await self._save(after)
        if before is None:
            # The first reading has nothing to compare with. Storing it is the
            # whole point: the next boot can tell.
            return []
        changes: list[ClockChange] = []
        if before.zone.identity != after.zone.identity:
            # A different zone: the person is somewhere else now.
            changes.append(ClockChange(CHANGE_ZONE, before, after))
        elif before.zone.offset_seconds != after.zone.offset_seconds:
            # The same zone, a different offset: daylight saving. The promise's
            # wall clock is untouched (P-85), so this is reported and nothing
            # has to be recomputed because of it.
            changes.append(ClockChange(CHANGE_DST, before, after))
        drift = self._drift(before, after)
        if drift is not None and abs(drift) > CLOCK_DRIFT_TOLERANCE_S:
            changes.append(ClockChange(CHANGE_CLOCK, before, after, drift))
        return changes

    def _drift(self, before: ClockObservation, after: ClockObservation) -> float | None:
        """How far the wall clock is from the monotonic reference (seconds).

        None when there is no usable reference: the monotonic clock does not
        survive a restart, so an observation that came from disk has none.
        """
        if before.monotonic is None or after.monotonic is None:
            return None
        elapsed = after.monotonic - before.monotonic
        wall = (after.utc - before.utc).total_seconds()
        return wall - elapsed

    async def _load(self) -> ClockObservation | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT value FROM app_meta WHERE key = :k"),
                    {"k": CLOCK_OBSERVATION_KEY},
                )
            ).first()
        if row is None:
            return None
        return ClockObservation.from_json(str(row[0]))

    async def _save(self, observation: ClockObservation) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO app_meta (key, value) VALUES (:k, :v)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """
                ),
                {"k": CLOCK_OBSERVATION_KEY, "v": observation.to_json()},
            )
