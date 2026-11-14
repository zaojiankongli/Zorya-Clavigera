from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sora.application.cadence import COMPANION, CadencePolicy
from sora.ports.clock import Clock, SystemClock

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PulseState:
    """What the pulse has done so far. Read-only for everything else."""

    ticks: int = 0
    skipped_busy: int = 0
    skipped_gap: int = 0
    fired: int = 0
    #: 上一次她真的开口的时刻。参与 ``now - last`` 减法，所以类型必须收紧：
    #: 一个 ISO 字符串或 epoch 数字会在这里抛一个难读的 TypeError。
    last_fired_at: datetime | None = None


class PresencePulse:
    """A fast watchdog that answers only one question: may she try to speak now?

    It decides nothing about content and touches no database. "A turn is in
    flight", "she just spoke" and the policy's gap are all in-memory facts.
    The one expensive question -- read the last user message, run the candidate
    sources and the suppression chain -- lives in ``on_ready``, so a 200 ms
    poll does not become five database reads a second.

    The existing 90 s snapshot pump keeps running: it refreshes the state the
    speaker reads. This pulse only decides WHEN to ask it, which is what the
    old fixed interval could not do -- she could not answer a three-second gap
    in the conversation, and she could hammer the same second.
    """

    def __init__(
        self,
        *,
        runs: Any,
        on_ready: Any,
        policy: CadencePolicy | None = None,
        clock: Clock | None = None,
    ) -> None:
        self._runs = runs
        self._on_ready = on_ready
        self._policy = policy or COMPANION
        self._clock = clock or SystemClock()
        self._state = PulseState()

    @property
    def policy(self) -> CadencePolicy:
        return self._policy

    @property
    def state(self) -> PulseState:
        return self._state

    def note_spoken(self) -> None:
        """The speaker said something; the gap starts now."""

        self._state.last_fired_at = self._clock.now()

    async def tick_once(self) -> str:
        """One evaluation. Returns the closed reason for the verdict."""

        self._state.ticks += 1
        if self._runs.has_active_run():
            self._state.skipped_busy += 1
            return "run_in_flight"
        last = self._state.last_fired_at
        if last is not None:
            gap = (self._clock.now() - last).total_seconds()
            if gap < self._policy.min_gap_s:
                self._state.skipped_gap += 1
                return "too_soon"
        spoke = await self._on_ready()
        if spoke is not None:
            self._state.fired += 1
            self.note_spoken()
            return "spoke"
        return "quiet"

    async def run(self) -> None:
        """The loop. Cancellation is the normal way out."""

        while True:
            await asyncio.sleep(self._policy.poll_interval_s)
            try:
                await self.tick_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - one bad tick must not stop the pulse
                logger.warning("presence pulse tick failed", exc_info=True)
