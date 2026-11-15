"""Run the curiosity sweep on a schedule (P-206).

P-204 built the producer and P-205 gave it a memory, but **nothing ever called it**: the
queue only filled when a test or the browser asked. This is the piece that makes it run,
and it is deliberately boring:

- **throttled**: at most once per `MIN_INTERVAL_MINUTES`, because the inputs (a paused
  goal, a missed ritual) change on the scale of days, not seconds;
- **never fatal**: a sweep that raises is logged and skipped. The heartbeat is the thing
  that keeps her alive; a curiosity is not worth breaking it for;
- **honest about nothing**: `[: 0]` returns 0 and the caller cannot tell "nothing to ask"
  from "not due yet" -- which is fine here, because neither is an error.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

logger = logging.getLogger(__name__)

#: How often the sweep may run. The inputs move on the scale of days (a pause that has
#: lasted two days, a ritual missed since its last occurrence), so a quarter of an hour
#: is already generous; a shorter interval would only burn reads.
MIN_INTERVAL_MINUTES = 30


class CuriositySweepRunner:
    """Owns "when", not "what": the producer decides which questions exist."""

    def __init__(self, producer: Any, *, clock: Any | None = None) -> None:
        self._producer = producer
        self._clock = clock
        self._last: datetime | None = None
        # P-207: the last COMPLETED sweep, so a surface can say when it last ran instead
        # of leaving the person to guess whether anything is happening at all.
        self.last_run_at: datetime | None = None
        self.last_added = 0

    def _now(self) -> datetime:
        if self._clock is not None and hasattr(self._clock, "now"):
            return self._clock.now()
        return datetime.now(UTC)

    def due(self, now: datetime | None = None) -> bool:
        moment = now or self._now()
        if self._last is None:
            return True
        return moment - self._last >= timedelta(minutes=MIN_INTERVAL_MINUTES)

    async def maybe_sweep(self, now: datetime | None = None) -> int:
        """Sweep when due. Returns how many questions were added (0 when not due)."""

        moment = now or self._now()
        if not self.due(moment):
            return 0
        # Stamp BEFORE the work: a sweep that raises must not be retried on every tick.
        self._last = moment
        try:
            added = await self._producer.sweep()
        except Exception:  # noqa: BLE001 - see the module docstring
            # 整次清扫被跳过：时间戳已经推进，下一次要等满一个间隔，所以要留痕。
            logger.warning("curiosity sweep skipped", exc_info=True)
            return 0
        self.last_run_at = moment
        self.last_added = len(added)
        return len(added)