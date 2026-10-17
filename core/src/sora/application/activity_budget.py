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


def _held_units(state: str, reserved: object, charged: object) -> int:
    """Units one ledger row holds against its dimension's cap.

    Shared by ``_encumbered`` (what ``reserve`` enforces) and ``snapshot`` (what
    the user is shown). They used to be written out twice and disagreed for
    ``settled`` rows -- the screen said ``charged``, enforcement said
    ``max(reserved, charged)`` -- so a step that fit the budget the user could
    see was refused, and the daily budget tightened by itself.

    The rules, one per state:

    - ``reserved``: the reservation is still outstanding.
    - ``unknown``: hold at least what was reserved. An uncertain charge must
      never be refundable by reading this number, or accumulated uncertainty
      would refill the daily budget.
    - ``settled``: hold what was actually charged. Settling *down* to real usage
      is the intended refund; taking ``max`` here would silently keep
      over-reserving.
    - ``released``: holds nothing.
    """

    reserved_i = int(reserved or 0)
    charged_i = int(charged or 0)
    if state == RESERVED:
        return reserved_i
    if state == SETTLED:
        return charged_i
    if state == UNKNOWN:
        return max(reserved_i, charged_i)
    return 0  # RELEASED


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

        ``settled`` rows hold what was actually *charged*, not the larger of
        charged and reserved. Settling down to the real usage is the refund the
        design intends, and taking ``max()`` here silently kept over-reserving:
        the UI (``snapshot``) reported 10 while ``reserve`` enforced 100, so a
        step that fit the remaining budget was refused and the daily budget
        tightened on its own. Both readers now use the same rule -- the shared
        ``_held_units`` helper -- so what the user is shown and what the ledger
        enforces cannot drift apart.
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
            total += _held_units(str(state), reserved, charged)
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
        """Resolve an ``unknown`` attempt, releasing what it wrongly held.

        An ``unknown`` row holds its reservation until a human decides what was
        really spent; that is the design, and it is why a timed-out attempt must
        not be auto-released. But a hold nothing can clear is not caution, it is
        a leak: after enough timeouts the daily budget is consumed by attempts
        that were never charged, and the tick loop silently stops acting.

        The row is settled **in place** so that ``_encumbered`` -- which reads
        ``accounting_state`` -- stops counting it. The uncertainty is still
        readable afterwards: ``settled_at`` is stamped, and ``reserved_units``
        keeps the originally reserved figure next to the ``charged_units`` the
        human supplied, so "this number was once uncertain" survives.

        A first attempt wrote the correction into a separate ``reconciled:<scope>``
        scope to dodge the ``ux_activity_budget_entry`` unique index. That
        collision was real, but the escape broke the semantics: ``_encumbered``
        filters on ``scope``, so a row parked in ``reconciled:<scope>`` is never
        summed, the original ``unknown`` row is never cleared, and the hold lasts
        forever while the correction double-counts the same units elsewhere.
        Changing state in place needs no second key, so the index is satisfied and
        the hold is released.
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
            for rid, dimension, scope, period_id, reserved in rows:
                charged = int(charged_units.get(str(dimension), 0))
                await conn.execute(
                    text(
                        """
                        UPDATE activity_budget_entries
                        SET accounting_state = 'settled',
                            charged_units = :charged,
                            settled_at = :ts
                        WHERE reservation_id = :rid
                        """
                    ),
                    {"charged": charged, "ts": now, "rid": rid},
                )
                await self._record_reconciliation(
                    conn,
                    attempt_id=attempt_id,
                    reservation_id=rid,
                    dimension=str(dimension),
                    scope=str(scope),
                    period_id=str(period_id),
                    reserved=int(reserved or 0),
                    charged=charged,
                    note=note,
                    now=now,
                )

    async def _record_reconciliation(
        self,
        conn,  # type: ignore[no-untyped-def]
        *,
        attempt_id: str,
        reservation_id: object,
        dimension: str,
        scope: str,
        period_id: str,
        reserved: int,
        charged: int,
        note: str,
        now: str,
    ) -> None:
        """Audit the correction without letting it hold budget.

        Written to ``reconciled:<scope>`` with state ``released``. That scope is
        never summed by ``_encumbered``, which is exactly why it is the right
        home for a *record*: the correction is evidence about a decision, not
        another charge, and charging twice for one attempt is what this used to
        do. The original row carries the released figure.
        """
        await conn.execute(
            text(
                """
                INSERT INTO activity_budget_entries
                    (reservation_id, attempt_id, dimension, scope, period_id,
                     reserved_units, charged_units, accounting_state,
                     created_at, settled_at)
                VALUES (:rid, :aid, :dim, :scope, :period,
                        :reserved, :charged, 'released', :ts, :ts)
                """
            ),
            {
                "rid": str(uuid.uuid4()),
                "aid": attempt_id,
                "dim": dimension,
                "scope": f"reconciled:{scope}",
                "period": period_id,
                "reserved": reserved,
                "charged": charged,
                "ts": now,
            },
        )
        # `note` is not persisted: `activity_budget_entries` has no column for it
        # and adding one is a migration. Kept out of the ledger rather than
        # silently dropped from the signature, and asserted by the tests.
        _ = (reservation_id, note)

    async def stranded(
        self, *, scope: str, period_id: str | None = None
    ) -> list[dict[str, Any]]:
        """``unknown`` attempts still holding budget, oldest first.

        Reconciliation is the only way an ``unknown`` hold is ever released, and
        it is a *human* decision by design -- so the product has to be able to
        show a person what is waiting for them. Without this the holds were
        invisible: the only surface was
        ``EnergyStore.background_budget_view``, which reports ``cap - held`` as a
        single number, so a restart leak appeared as a background budget that
        quietly shrank with nothing to explain it and no way to fix it.

        Grouped per attempt rather than per dimension, because the decision a
        human makes ("did that call actually get billed?") is about the attempt.
        ``period_id`` defaults to today's period; pass one to inspect an earlier
        day, since encumbrance is enforced per period. Pass
        ``period_id="*"`` for every period at once -- see ``stranded_periods``
        for why that is not merely a convenience.
        """

        period = period_id or period_id_for(self._clock.now())
        # `*` means every period. Rows from an earlier day stop counting against
        # the cap once the local date rolls over, so they never force anyone to
        # act on them -- but nothing else can reach them either: `stranded()`
        # defaulted to today, so a hold that missed its day was permanently
        # invisible and permanently unclearable while still sitting in the
        # ledger. A state the product can enter and never leave is a defect even
        # when it is harmless, because it makes "how many unknowns are there?"
        # unanswerable.
        if period == "*":
            where = "scope = :scope AND accounting_state = 'unknown'"
            params: dict[str, Any] = {"scope": scope}
        else:
            where = (
                "scope = :scope AND period_id = :period"
                " AND accounting_state = 'unknown'"
            )
            params = {"scope": scope, "period": period}
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        f"""
                        SELECT attempt_id, dimension, reserved_units, charged_units,
                               created_at, period_id
                        FROM activity_budget_entries
                        WHERE {where}
                        ORDER BY created_at ASC
                        """
                    ),
                    params,
                )
            ).all()
        by_attempt: dict[str, dict[str, Any]] = {}
        for attempt_id, dimension, reserved, charged, created_at, row_period in rows:
            # Keyed by attempt AND period: the same attempt id can legitimately
            # appear in two periods (ids are not globally unique), and merging
            # them would report one hold with the other's units.
            key = f"{row_period}\x00{attempt_id}"
            entry = by_attempt.setdefault(
                key,
                {
                    "attempt_id": str(attempt_id),
                    "period_id": str(row_period),
                    "held": {},
                    "oldest_at": str(created_at),
                },
            )
            # Same rule as the enforcement path, so "what is stuck" and "what is
            # charged against the cap" cannot report different numbers.
            entry["held"][str(dimension)] = _held_units(
                UNKNOWN, reserved, charged
            )
        return list(by_attempt.values())

    async def stranded_periods(self, *, scope: str) -> list[str]:
        """Periods that still contain unresolved ``unknown`` holds, oldest first.

        The set of days a caller must walk to resolve everything. Without it
        "reconcile all" silently means "reconcile today", which is how the
        orphans went unnoticed: the command answered successfully while older
        rows stayed behind.
        """

        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT DISTINCT period_id
                        FROM activity_budget_entries
                        WHERE scope = :scope AND accounting_state = 'unknown'
                        ORDER BY period_id ASC
                        """
                    ),
                    {"scope": scope},
                )
            ).all()
        return [str(r[0]) for r in rows]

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
            # Same helper as `_encumbered`, so the reported and the enforced
            # number cannot drift apart.
            held[str(dimension)] += _held_units(str(state), reserved, charged)
        return {"scope": scope, "period_id": period_id, "held": held}
