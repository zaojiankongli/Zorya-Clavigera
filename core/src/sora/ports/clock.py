"""Clock port (B1): the single sanctioned source of "now" for life paths.

Life paths need injectable time so multi-day behaviour (quiet hours, budgets,
expiries, missed rituals) is testable without sleeping and without a second
wall-clock truth. Anything that needs the current time in the initiative /
prospective / ritual / runtime paths reads a ``Clock``; the default assembly
wires :class:`SystemClock`, tests wire :class:`FakeClock`.

The port returns tz-aware UTC datetimes. Quiet-hours logic converts to the
LOCAL wall clock at the decision site (``now.astimezone()``), which is a
property of the machine the companion lives on, not of the clock.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class Clock(Protocol):
    """Minimal time source: one method, tz-aware UTC result."""

    def now(self) -> datetime: ...


# How late a commitment may be before it counts as missed rather than due.
# Declared here, beside the clock, because both the life-loop reminder
# producer and the agenda sweep must answer "how late is late" the same way:
# a second definition in either place would let the two disagree about the
# same commitment. One day: past it, expiring is the honest outcome and
# re-reminding would be nagging about a loop nobody is holding open.
DUE_GRACE = timedelta(days=1)


class SystemClock:
    """Default clock: the machine's wall clock."""

    def now(self) -> datetime:
        return datetime.now(UTC)


class FakeClock:
    """Test clock: a fixed instant the test advances explicitly.

    Advancing never runs backward silently — a non-positive delta raises, so a
    test cannot accidentally assert behaviour for a time it never reached.
    """

    def __init__(self, start: datetime) -> None:
        if start.tzinfo is None:
            raise ValueError("FakeClock needs a tz-aware start instant")
        self._current = start

    def now(self) -> datetime:
        return self._current

    def advance(self, **delta: Any) -> None:
        step = timedelta(**delta)
        if step <= timedelta(0):
            raise ValueError(f"FakeClock.advance needs a positive delta, got {step}")
        self._current = self._current + step
