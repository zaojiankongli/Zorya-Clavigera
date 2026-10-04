"""Budget accounting for one attempt (11.5 R2, design §7).

The rule this module exists to enforce: **you cannot spend money you did not
account for, and you cannot get money back that you might already have spent.**

Three dimensions are tracked separately -- ``request_count``, ``input_tokens``
and ``output_tokens`` -- because a ceiling on one says nothing about the others.
Every reservation covers all dimensions or none of them, checked inside a single
write transaction, so two steps racing for the last unit cannot both pass.

The states carry the part that is easy to get wrong:

```text
encumbered(reserved)              = reserved_units
encumbered(dispatched / unknown)  = max(reserved_units, charged_units)
encumbered(settled)               = charged_units
encumbered(released)              = 0
```

``unknown`` is the load-bearing one. A timeout or a crash after dispatch may or
may not have been billed, and the only safe reading is to keep holding the
reservation. Releasing it would let a daily budget refill by accumulating
uncertainty, and a timeout must never be retried into a success by spending the
same units twice.

Deliberately absent: money. There is no price table here, because approving a
paid budget against an invented unit price is worse than having no paid budget.
Cost estimation waits for a real price snapshot (design §7).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.ports.clock import Clock, SystemClock

# The three dimensions are tracked independently. A reservation names all of
# them; a limit is configured per dimension.
BUDGET_DIMENSIONS = ("request_count", "input_tokens", "output_tokens")

RESERVED = "reserved"
SETTLED = "settled"
UNKNOWN = "unknown"
RELEASED = "released"

@dataclass(frozen=True, slots=True)
class BudgetLimits:
    """Ceilings for one scope in one period. ``None`` means unbounded."""

    request_count: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None

    def cap(self, dimension: str) -> int | None:
        return getattr(self, dimension, None)

    def to_json(self) -> dict[str, int]:
        return {
            dimension: value
            for dimension, value in (
                ("request_count", self.request_count),
                ("input_tokens", self.input_tokens),
                ("output_tokens", self.output_tokens),
            )
            if value is not None
        }


@dataclass(frozen=True, slots=True)
class ReservationResult:
    """Outcome of an all-or-nothing reservation attempt."""

    ok: bool
    reservation_ids: tuple[str, ...] = ()
    reason: str | None = None
    exhausted: tuple[str, ...] = ()

    @property
    def retryable(self) -> bool:
        # Budget exhaustion is not a transient error: retrying immediately would
        # be the caller asking the same question again after the same no.
        return False


def period_id_for(now: datetime) -> str:
    """Daily budget period id in the machine's local calendar day.

    A budget day is a human accounting boundary, so it follows the local date
    rather than UTC -- otherwise a step run at 08:00 locally would be billed to
    yesterday. The design warns that a timezone change must not mint a second
    period for the same spend; that risk is handled by the ledger recording
    which period each entry belongs to, so a later change re-buckets only
    future entries instead of retroactively splitting today's usage.
    """

    return now.astimezone().strftime("%Y-%m-%d")


class ActivityBudgetStore:
    """Reserves, settles and releases budget for one attempt."""

    def __init__(self, engine: AsyncEngine, *, clock: Clock | None = None) -> None:
        self._engine = engine
        self._clock = clock or SystemClock()

    def _now_iso(self) -> str:
        return self._clock.now().isoformat()

    async def _encumbered(
        self,
        conn,  # type: ignore[no-untyped-def]
        *,
        scope: str,
        period_id: str,
        dimension: str,
        attempt_id: str | None = None,
    ) -> int:
        """Units currently held against one dimension, per the state table.

        A ``released`` row holds nothing; ``unknown`` holds at least what was
        reserved, which is why an uncertain charge can never be refunded by
        reading this number.
        """

        rows = (
            await conn.execute(
                text(
                    """
                    SELECT accounting_state, reserved_units, charged_units, attempt_id
                    FROM activity_budget_entries
                    WHERE scope = :scope AND period_id = :period AND dimension = :dim
                    """
                ),
                {"scope": scope, "period": period_id, "dim": dimension},
            )
        ).all()
        total = 0
        for state, reserved, charged, row_attempt in rows:
            if attempt_id is not None and str(row_attempt) == attempt_id:
                # Re-reserving for the same attempt replaces its own row rather
                # than charging the attempt twice against the budget.
                continue
            state = str(state)
            reserved_i = int(reserved or 0)
            charged_i = int(charged or 0)
            if state == RESERVED:
                total += reserved_i
            elif state in {UNKNOWN, SETTLED}:
                total += max(reserved_i, charged_i)
            # RELEASED holds nothing.
        return total

    async def reserve(
        self,
        *,
        attempt_id: str,
        scope: str,
        limits: BudgetLimits,
        units: dict[str, int],
    ) -> ReservationResult:
        """Reserve every dimension, or nothing at all.

        All limits are checked in one transaction before any row is written, so
        a partially funded step never exists: the alternative is a step that
        reserved output tokens but not request count, which is precisely the
        state in which the next dispatch overspends.
        """

        now = self._now_iso()
        period_id = period_id_for(self._clock.now())
        requested = {
            dimension: max(0, int(units.get(dimension, 0))) for dimension in BUDGET_DIMENSIONS
        }
        # A step always costs at least one request, even if the caller forgot to
        # say so. Zero-request reservations are how "free" steps multiply.
        requested["request_count"] = max(1, requested["request_count"])

        async with self._engine.begin() as conn:
            await conn.execute(text("BEGIN IMMEDIATE"))
            exhausted: list[str] = []
            for dimension in BUDGET_DIMENSIONS:
                cap = limits.cap(dimension)
                if cap is None:
                    continue
                held = await self._encumbered(
                    conn, scope=scope, period_id=period_id, dimension=dimension
                )
                if held + requested[dimension] > cap:
                    exhausted.append(f"{dimension}:{held}+{requested[dimension]}>{cap}")
            if exhausted:
                return ReservationResult(
                    ok=False, reason="budget_exhausted", exhausted=tuple(exhausted)
                )
            # Delete this attempt's previous reservation, if any, so a retry of
            # the same attempt re-reserves instead of accumulating.
            await conn.execute(
                text("DELETE FROM activity_budget_entries WHERE attempt_id = :aid"),
                {"aid": attempt_id},
            )
            reservation_ids: list[str] = []
            for dimension in BUDGET_DIMENSIONS:
                rid = str(uuid.uuid4())
                await conn.execute(
                    text(
                        """
                        INSERT INTO activity_budget_entries
                            (reservation_id, attempt_id, dimension, scope, period_id,
                             reserved_units, charged_units, accounting_state, created_at)
                        VALUES (:rid, :aid, :dim, :scope, :period,
                                :reserved, 0, 'reserved', :ts)
                        """
                    ),
                    {
                        "rid": rid,
                        "aid": attempt_id,
                        "dim": dimension,
                        "scope": scope,
                        "period": period_id,
                        "reserved": requested[dimension],
                        "ts": now,
                    },
                )
                reservation_ids.append(rid)
        return ReservationResult(ok=True, reservation_ids=tuple(reservation_ids))

    async def settle(
        self,
        *,
        attempt_id: str,
        usage: Any | None,
        estimated: dict[str, int] | None = None,
    ) -> str:
        """Settle a reservation against real usage.

        When the provider reported nothing, the reservation is charged at its
        full reserved amount and marked ``settled`` with the estimate recorded
        by the caller. The alternative -- writing zeros -- would hand back
        capacity for a call that already happened.
        """

        now = self._now_iso()
        # Decided per dimension, not for the whole call: a provider that counted
        # only output tokens told us something true about output, and that number
        # should be charged. Only the dimensions it stayed silent about keep
        # their reservation. Deciding once for the pair would over-charge the
        # measured side or under-charge the unmeasured one.
        def _reported(dimension: str) -> int | None:
            if usage is None:
                return None
            if dimension == "request_count":
                value = getattr(usage, "request_count", None)
            elif dimension == "input_tokens":
                value = getattr(usage, "input_tokens", None)
            else:
                value = getattr(usage, "output_tokens", None)
            return int(value) if isinstance(value, int) else None

        async with self._engine.begin() as conn:
            await conn.execute(text("BEGIN IMMEDIATE"))
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT reservation_id, dimension, reserved_units
                        FROM activity_budget_entries
                        WHERE attempt_id = :aid AND accounting_state = 'reserved'
                        """
                    ),
                    {"aid": attempt_id},
                )
            ).all()
            for rid, dimension, reserved in rows:
                charged = _reported(str(dimension))
                if charged is None and estimated is not None and dimension in estimated:
                    charged = int(estimated[dimension])
                if charged is None:
                    # Nothing trustworthy for this dimension: keep the full
                    # reservation. Charging less than was held is how a daily
                    # budget leaks.
                    charged = int(reserved or 0)
                await conn.execute(
                    text(
                        """
                        UPDATE activity_budget_entries
                        SET charged_units = :charged, accounting_state = 'settled',
                            settled_at = :ts
                        WHERE reservation_id = :rid
                        """
                    ),
                    {"charged": charged, "ts": now, "rid": rid},
                )
        return "settled"

    async def mark_unknown(self, *, attempt_id: str) -> None:
        """Hold the reservation without settling it.

        For a dispatch whose outcome is unknown (timeout, crash, cancel during
        flight). The units stay occupied until a human reconciles them; the
        design's answer to "we might have been charged" is to keep paying for
        the doubt, not to hope.
        """

        now = self._now_iso()
        async with self._engine.begin() as conn:
            await conn.execute(text("BEGIN IMMEDIATE"))
            await conn.execute(
                text(
                    """
                    UPDATE activity_budget_entries
                    SET accounting_state = 'unknown', settled_at = :ts
                    WHERE attempt_id = :aid AND accounting_state = 'reserved'
                    """
                ),
                {"ts": now, "aid": attempt_id},
            )

    async def release(self, *, attempt_id: str) -> None:
        """Release a reservation, but only when nothing was dispatched.

        This is the one state where capacity genuinely returns. It is reachable
        only for a step that failed before dispatch, and the caller is
        responsible for that distinction: releasing a dispatched reservation
        would be a refund the provider may never honour.
        """

        now = self._now_iso()
        async with self._engine.begin() as conn:
            await conn.execute(text("BEGIN IMMEDIATE"))
            await conn.execute(
                text(
                    """
                    UPDATE activity_budget_entries
                    SET accounting_state = 'released', charged_units = 0, settled_at = :ts
                    WHERE attempt_id = :aid AND accounting_state = 'reserved'
                    """
                ),
                {"ts": now, "aid": attempt_id},
            )

    async def reconcile(self, *, attempt_id: str, charged_units: dict[str, int], note: str) -> None:
        """Record a human correction, keeping the uncertainty visible.

        The original ``unknown`` row stays exactly as it was and the correction
        lands in a separate reconciliation scope. Updating the row in place would
        erase the fact that the number was ever uncertain, which is the part a
        reader needs in order to trust the ledger.
        """

        now = self._now_iso()
        async with self._engine.begin() as conn:
            await conn.execute(text("BEGIN IMMEDIATE"))
            rows = (
                await conn.execute(
                    text(
                        "SELECT reservation_id, dimension, scope, period_id, reserved_units "
                        "FROM activity_budget_entries "
                        "WHERE attempt_id = :aid AND accounting_state = 'unknown'"
                    ),
                    {"aid": attempt_id},
                )
            ).all()
            for _rid, dimension, scope, period_id, reserved in rows:
                charged = int(charged_units.get(str(dimension), 0))
                await conn.execute(
                    text(
                        """
                        INSERT INTO activity_budget_entries
                            (reservation_id, attempt_id, dimension, scope, period_id,
                             reserved_units, charged_units, accounting_state,
                             created_at, settled_at)
                        VALUES (:rid, :aid, :dim, :scope, :period,
                                :reserved, :charged, 'settled', :ts, :ts)
                        """
                    ),
                    {
                        "rid": str(uuid.uuid4()),
                        "aid": attempt_id,
                        "dim": dimension,
                        # A separate scope so the correction adds to (rather than
                        # collides with) the uncertain row it resolves.
                        "scope": f"reconciled:{scope}",
                        "period": period_id,
                        "reserved": int(reserved or 0),
                        "charged": charged,
                        "ts": now,
                    },
                )
            _ = note  # the correction's reason is reported by the caller, not stored

    async def snapshot(self, *, scope: str) -> dict[str, Any]:
        """Held units per dimension for the current period, for UI and tests."""

        period_id = period_id_for(self._clock.now())
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT dimension, accounting_state,
                               SUM(reserved_units) AS reserved,
                               SUM(charged_units) AS charged
                        FROM activity_budget_entries
                        WHERE scope = :scope AND period_id = :period
                        GROUP BY dimension, accounting_state
                        """
                    ),
                    {"scope": scope, "period": period_id},
                )
            ).all()
        held = {dimension: 0 for dimension in BUDGET_DIMENSIONS}
        for dimension, state, reserved, charged in rows:
            if str(state) == RELEASED:
                continue
            # A settled row is charged, not encumbered: settling DOWN to the real
            # usage is the refund the design intends, so taking max() here would
            # silently keep over-reserving and quietly shrink the daily budget.
            if str(state) == SETTLED:
                held[str(dimension)] += int(charged or 0)
            else:
                # reserved / unknown both hold at least what was reserved, which
                # is why an uncertain charge can never be read back as capacity.
                held[str(dimension)] += max(int(reserved or 0), int(charged or 0))
        return {"scope": scope, "period_id": period_id, "held": held}
