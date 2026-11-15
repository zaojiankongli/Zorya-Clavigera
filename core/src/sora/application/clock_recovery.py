"""temporal-rituals §5 steps 2 and 3: notice the clock moved, recompute what it made stale.

temporal-rituals §5, the recovery flow:

    1. compute the operational gap
    2. **detect a system clock / timezone change**
    3. **recompute the virtual schedule, energy and calendar**
    4. mark real tasks paused, do not invent progress
    5. reconcile the intentions that came due
    6. build a ReunionContext, not an emotion

Step 2 lives in ``sora.presence.clock_watch`` (it only notices). This module is
steps 2 and 3 together, because the second one is meaningless without the
first: nothing is recomputed unless something moved.

WHAT A ZONE CHANGE MAKES STALE, and what it does not:

* **The ritual chain** -- a chain of promises written in the old zone is still
  anchored to that zone's hour. The re-anchor moves the OPEN occurrence to
  the promised wall clock in the zone the person is in now (the P-86
  operation on the temporal store).
* **The calendar** -- ``life_day_events.day`` is the LOCAL date a fact is
  filed under, and the zone moved that boundary. The instant did not move, so
  the label is recomputed from it: the fact stays, the day it belongs to
  follows the person.
* **The virtual schedule** (her workday phases) and **the energy** (today's
  load) are DERIVED at read time from the local clock, so they follow the
  zone by themselves. They are read here anyway, so the report says what she
  looks like now instead of saying nothing.

and what it does NOT touch, on purpose:

* **The absence.** The gap is measured in UTC, and a timezone change does not
  move UTC -- so the person is not read as having been away for longer. That
  is §13's "a timezone change is recorded as a long absence" and it is a
  property of the arithmetic, not a correction applied afterwards.
* **The facts.** Nothing is rewritten: a day row keeps the instant it happened
  and the summary that was written at the time. Only the day it is filed
  under is recomputed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sora.presence.clock_watch import CHANGE_ZONE, ClockChange, ClockWatch
from sora.presence.temporal import LocalClock

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ClockRecoveryReport:
    """What the recovery did, in facts that can be read back.

    ``changes`` says what moved (empty when nothing did); ``reanchored`` lists
    the ritual occurrences the re-anchor moved; ``calendar_days_moved`` counts
    the day rows that were re-labelled. The last two are the visible effect of
    the change, and they are zero when there was nothing to move.
    """

    changes: tuple[dict[str, Any], ...] = ()
    reanchored: tuple[dict[str, Any], ...] = ()
    normalised: tuple[dict[str, Any], ...] = ()
    calendar_days_moved: int = 0
    schedule_phase: str | None = None
    energy: dict[str, Any] | None = None

    @property
    def changed(self) -> bool:
        """Did anything move at all?"""

        return bool(self.changes)

    @property
    def zone_changed(self) -> bool:
        """Did the person move to another timezone?"""

        return any(str(c.get("kind")) == CHANGE_ZONE for c in self.changes)

    def to_payload(self) -> dict[str, Any]:
        """The report as a plain payload (IPC / logging)."""

        return {
            "changes": list(self.changes),
            "reanchored": list(self.reanchored),
            "normalised": list(self.normalised),
            "calendar_days_moved": self.calendar_days_moved,
            "schedule_phase": self.schedule_phase,
            "energy": self.energy,
        }


class ClockRecovery:
    """Steps 2 and 3 of the recovery flow, in one place.

    Every store it touches is optional: a minimal context (tests, a sealed
    boot) can still run the recovery and get a report about the clock alone.
    A failure in one of them must not stop the boot -- a wrong phase is better
    than no app -- so each read is guarded and the report says what it could
    not do.
    """

    def __init__(
        self,
        *,
        watch: ClockWatch,
        local_clock: Any | None = None,
        temporal: Any | None = None,
        life_day: Any | None = None,
        companion_life: Any | None = None,
        energy: Any | None = None,
    ) -> None:
        self._watch = watch
        # The machine's own zone: one fact, injected so a test that moves the
        # zone can say so. In production it is the OS's rules.
        self._local = local_clock or LocalClock()
        self._temporal = temporal
        self._life_day = life_day
        self._companion_life = companion_life
        self._energy = energy

    async def run(self, now: datetime) -> ClockRecoveryReport:
        """Detect, then recompute what the change made stale.

        ``now`` is the instant the recovery is happening at (UTC). It is passed
        in rather than read from a second clock so the recovery and the rest of
        the boot agree on what "now" is.
        """

        changes = await self._watch.detect()
        described = tuple(self._describe(c) for c in changes)
        # Every boot: the open chain's stamps are written down in the machine's
        # current zone, so the promise (the wall-clock hour) is readable out of
        # them. A stamp left over from before that rule existed carries UTC,
        # and a UTC stamp reads back as the UTC wall hour -- so an old row
        # would step to the wrong hour exactly once. The instant never moves.
        normalised = await self._normalise_stamps()
        if not any(c.kind == CHANGE_ZONE for c in changes):
            # Nothing about where the person is moved. A daylight-saving change
            # keeps the wall clock (P-85), and a clock jump has nothing stored
            # under a day label to re-file -- both are reported and neither
            # needs a recompute.
            return ClockRecoveryReport(changes=described, normalised=normalised)
        reanchored = await self._reanchor()
        moved = await self._recompute_calendar()
        return ClockRecoveryReport(
            changes=described,
            reanchored=reanchored,
            normalised=normalised,
            calendar_days_moved=moved,
            schedule_phase=await self._schedule_phase(now),
            energy=await self._energy_view(now),
        )

    @staticmethod
    def _describe(change: ClockChange) -> dict[str, Any]:
        return {
            "kind": change.kind,
            "from_offset_seconds": change.before.zone.offset_seconds,
            "to_offset_seconds": change.after.zone.offset_seconds,
            "from_identity": change.before.zone.identity,
            "to_identity": change.after.zone.identity,
            "drift_seconds": change.drift_seconds,
            "at": change.after.utc.isoformat(),
        }

    async def _normalise_stamps(self) -> tuple[dict[str, Any], ...]:
        """Write the open chain's stamps down in the machine's current zone."""

        if self._temporal is None:
            return ()
        try:
            changed = await self._temporal.normalise_pending_stamps()
        except Exception:  # noqa: BLE001 - a failed repair must not stop boot
            logger.warning("clock recovery: stamp normalise failed", exc_info=True)
            return ()
        return tuple(dict(row) for row in (changed or []))

    async def _reanchor(self) -> tuple[dict[str, Any], ...]:
        """Move the open ritual occurrences to where the person is now."""

        if self._temporal is None:
            return ()
        try:
            moved = await self._temporal.reanchor_pending()
        except Exception:  # noqa: BLE001 - a failed re-anchor must not stop boot
            logger.warning("clock recovery: ritual re-anchor failed", exc_info=True)
            return ()
        return tuple(dict(row) for row in (moved or []))

    async def _recompute_calendar(self) -> int:
        """Re-file the day rows under the day they belong to now."""

        if self._life_day is None:
            return 0
        try:
            return int(await self._life_day.recompute_days())
        except Exception:  # noqa: BLE001 - a failed recompute must not stop boot
            logger.warning("clock recovery: calendar recompute failed", exc_info=True)
            return 0

    def _local_now(self, now: datetime) -> datetime:
        """``now`` as an aware instant in the machine's current zone.

        The local wall clock is read off this datetime's hour, so the local
        clock has to hand back an aware instant in the machine's OWN zone --
        which is what ``LocalClock.to_instant`` does (``naive.astimezone()``).
        """

        return self._local.to_instant(self._local.to_local(now))

    async def _schedule_phase(self, now: datetime) -> str | None:
        """Her phase in the zone she is in now (the virtual schedule)."""

        if self._companion_life is None:
            return None
        try:
            phase = await self._companion_life.derive_life_state(self._local_now(now))
        except Exception:  # noqa: BLE001 - a broken read is "unknown", not a crash
            logger.warning("clock recovery: schedule phase read failed", exc_info=True)
            return None
        return phase.phase

    async def _energy_view(self, now: datetime) -> dict[str, Any] | None:
        """Today's load in the zone she is in now (the energy read)."""

        if self._energy is None:
            return None
        try:
            return await self._energy.load_view(now=self._local_now(now))
        except Exception:  # noqa: BLE001 - a broken read is "unknown", not a crash
            logger.warning("clock recovery: energy read failed", exc_info=True)
            return None
