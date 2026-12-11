"""EnergyStore: the load read face (goals-life §8).

Design: docs/compose/spec/energy-load-20261013.md. §8 declares four
resource fields; an audit found two of them already have a home:

  * ``cognitive_energy`` IS ``companion_needs.rest`` (its display label is
    literally 认知负荷 -- needs_vocab.py), so this module PROJECTS it and
    never recomputes or duplicates it;
  * ``background_budget`` lives in the autonomy budget ledger, so this
    module reads ``ActivityBudgetStore.snapshot`` instead of keeping a
    second tally.

The other two (``interaction_load``, ``social_energy``) had no measure at
all: the existing chat budget ledger measures the USER's spend, not hers.

So this module declares no table and writes no row. A new table would need
its own entry in cognition/sources.py's SOURCE_PROPAGATION_RULES or a
forgotten source would leave the row behind (A1), and two of the four
fields would then exist twice -- the "second parallel mechanism" the
architecture-evolution proposal §0 warns against.

The one thing §8 asks that nothing did yet: "Energy 影响活动和表达长度"
-- a load READ something can consume. This is that read.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.ports.clock import Clock, SystemClock
from sora.presence.temporal import LocalClock

logger = logging.getLogger(__name__)

# Interaction-intensity bands, pre-registered so the thresholds are a
# property of the code rather than a number a later reader has to guess:
# a day of messages (user + assistant) at or below LOW is quiet, MID is a
# normal conversation, above HIGH she has been talking a lot today.
LOAD_LOW_MAX = 6
LOAD_MID_MAX = 20

# Social energy is the reciprocal of the load scale: a day that has already
# carried LOAD_MID_MAX messages has nothing left to give, and a quiet day has
# all of it. One scale, so the two bands cannot drift apart.
_SOCIAL_SCALE = LOAD_LOW_MAX + LOAD_MID_MAX

# Three bands only, never a float: the shell and the prompt both get a
# word, the same discipline needs §3 uses (a score invites reading a
# dashboard as a mood).
BAND_LOW = "low"
BAND_MID = "mid"
BAND_HIGH = "high"


def _band_for_count(count: int) -> str:
    if count <= LOAD_LOW_MAX:
        return BAND_LOW
    if count <= LOAD_MID_MAX:
        return BAND_MID
    return BAND_HIGH


def _utc_now() -> datetime:
    return datetime.now(UTC)


class EnergyStore:
    """Read-only projection of her current load (goals-life §8)."""

    def __init__(
        self,
        engine: AsyncEngine,
        *,
        clock: Clock | None = None,
        local_clock: Any | None = None,
    ) -> None:
        self._engine = engine
        self._clock = clock or SystemClock()
        # The machine's own zone: one fact, injected so a test that moves the
        # zone can say so (the clock-change slice, temporal-rituals §5 step 3).
        self._local_clock = local_clock or LocalClock()

    def _now(self) -> datetime:
        return self._clock.now()

    async def _today_message_count(self, *, now: datetime) -> int:
        """Messages exchanged today, local calendar day.

        The day boundary follows the machine's local date -- the same
        boundary ``ActivityBudgetStore.period_id_for`` uses, so "today" means
        one thing across the load read and the budget ledger.
        """
        local = self._local_clock.to_local(now)
        start = local.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start.replace(hour=23, minute=59, second=59, microsecond=999999)
        # The rows are stored in UTC, so the window has to be compared in UTC
        # as well. Comparing a UTC stamp with a local-offset stamp as TEXT
        # orders them by the digits they were written with, not by the instant
        # they name: a message at 04:00 in a +08 zone is stored as
        # "2026-10-20T20:00:00.000000+00:00", while a local-midnight bound
        # reads "2026-10-21T00:00:00+08:00" -- the row sorted BEFORE the
        # bound and the small hours of every single day went missing.
        start_utc = self._local_clock.to_instant(start).astimezone(UTC)
        end_utc = self._local_clock.to_instant(end).astimezone(UTC)
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT COUNT(*) FROM messages
                        WHERE created_at >= :start AND created_at <= :end
                          AND COALESCE(turn_origin, '') != 'group-observed'
                        """
                    ),
                    {"start": start_utc.isoformat(), "end": end_utc.isoformat()},
                )
            ).first()
        return int(row[0]) if row is not None else 0

    async def _cognitive_load_band(self) -> str | None:
        """Project the existing load signal; never recompute it.

        ``rest`` is the single copy of cognitive load (its label is 认知负荷).
        A second computation here would drift from it and then need a slice
        of its own to keep them in step.
        """
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT level FROM companion_needs WHERE need_id = 'rest'")
                )
            ).first()
        if row is None:
            return None
        from sora.presence.needs import band_of

        # band_of is the one band function, so this read and the needs view
        # can never disagree about the same level.
        return band_of(float(row[0]))

    async def background_budget_view(
        self, ledger: Any | None, limits: Any | None, dimensions: tuple[str, ...]
    ) -> dict[str, int] | None:
        """Remaining autonomy budget per dimension, or None when unconfigured.

        Reads the ledger that already exists (``ActivityBudgetStore``) rather
        than keeping a second tally. None when the store or its limits are
        absent: a missing dimension must not invent a denominator
        (chat-budget-guard §4).

        ``ledger`` and ``limits`` are *different objects*, and the parameter was
        once named ``budget`` for the store, which is how a caller came to pass
        the caps in and get a permanent None (the AttributeError below was
        swallowed by the fail-soft catch). The names now say which is which.

        ``dimensions`` is passed in rather than imported: the budget module is
        a HIGHER layer than this one, and the layering gate counts a
        function-local import as a dependency just the same. The caller (an
        L3 service or the handler) owns that knowledge and hands it down.
        """
        if ledger is None or limits is None:
            return None
        try:
            snapshot = await ledger.snapshot(scope="autonomy")
        except Exception:  # noqa: BLE001 - a read failure is "unknown", not a crash
            logger.warning("energy: budget ledger read failed", exc_info=True)
            return None
        held = snapshot.get("held") or {}
        remaining: dict[str, int] = {}
        for dimension in dimensions:
            cap = int(getattr(limits, dimension, 0) or 0)
            remaining[dimension] = max(0, cap - int(held.get(dimension, 0) or 0))
        return remaining

    async def load_view(self, *, now: datetime | None = None) -> dict[str, Any]:
        """The content-free load read: bands, never floats.

        ``background_budget`` is filled in by :meth:`background_budget_view`
        (it needs the ledger, which the caller owns); ``social_energy`` stays
        neutral on a day with no conversation at all -- an empty database is
        not evidence that she wants to talk.
        """
        now = now or self._now()
        count = await self._today_message_count(now=now)
        load = _band_for_count(count)
        # Social energy is the day's reciprocal: the more she has been
        # talking, the less she has left today. No conversation means no
        # claim either way.
        social = BAND_MID if count == 0 else _band_for_count(_SOCIAL_SCALE - count)
        return {
            "interaction_load": load,
            "interaction_count": count,
            "social_energy": social,
            "cognitive_load": await self._cognitive_load_band(),
            "background_budget": None,
            "now": now.isoformat(),
        }
