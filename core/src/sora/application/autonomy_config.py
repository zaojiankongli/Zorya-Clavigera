"""Runtime write entrance for the autonomy switch and budget (11.5 B4 R12).

Until this module the switch existed only as ``SORA_AUTONOMY_ENABLED`` read once
at startup, and the budget only as ``SORA_BUDGET_*``. That made the two answers
a user most needs unreachable: "stop her now" and "she may start now" both
required editing an environment variable and restarting Core. The read side
already existed (``autonomy.status``); this is the write side, built to the
constraints the design review left with it:

1. **Turning autonomy off preempts the step in flight** through the existing
   ``StepCoordinator.invalidate`` path -- the same one a user turn and a vault
   seal use. The attempt ends ``interrupted``, its reservation stays ``unknown``
   (the call may already have been billed), and the project stays active.
2. **A budget change means "no new spending beyond the new cap"**, never a
   refund: the ledger's held reservations keep their encumbrance and the next
   ``reserve`` is simply measured against the new ceiling. A cap below what is
   already held does not unwind history; it only refuses the next step.
3. **Every decision is an event with evidence**, mirroring the consent gate
   (``companion_project_consents``): an append-only ledger, resolved by rowid
   so same-tick writes are deterministic, and the last decision survives a
   restart -- a re-launch must not silently re-enable spending the user stopped
   (or silently re-disable what they allowed).
4. **The default is still off.** An empty ledger behaves exactly like before:
   env-derived policy, ``enabled=False``.

The heartbeat question is kept separate from the spending question on purpose
(R4): starting the tick loop is scheduling; ``AutonomyPolicy.enabled`` is
whether she may spend. ``heartbeat_should_run`` makes that split explicit so
"reminders exist" and "she works unprompted" stay independently observable.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.application.activity_autonomy import AutonomyPolicy
from sora.application.activity_budget import BudgetLimits
from sora.ports.clock import Clock, SystemClock


def normalize_hours(
    start: int | None,
    end: int | None,
    *,
    current_start: int,
    current_end: int,
) -> tuple[int, int]:
    """Validate an allowed-hours window; ``None`` keeps the current value.

    Hours must be a full pair or no change at all: a window with only one end
    re-specified is a client bug, and guessing the other end would be deciding
    when she is allowed to spend. ``start == end`` is refused because
    :meth:`AutonomyPolicy.allows_hour` reads it as an always-empty window -- a
    configuration that looks like "at noon" but means "never".
    """

    if (start is None) != (end is None):
        raise ValueError("allowed hours must be given as a start/end pair")
    if start is None or end is None:
        return int(current_start), int(current_end)
    for value in (start, end):
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 23:
            raise ValueError(f"allowed hour out of range: {value}")
    if start == end:
        raise ValueError("allowed hours window is empty: start and end are equal")
    return int(start), int(end)


def normalize_budget_dimension(value: Any, name: str) -> int:
    """One budget cap: a non-negative integer or nothing.

    Zero is a real decision (spend nothing), so it is accepted; anything
    negative or non-numeric is refused rather than silently mapped to the
    default -- an IPC caller who misspells a field must not get "unlimited".
    """

    if value is None:
        raise ValueError(f"missing budget cap: {name}")
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"budget cap must be an integer: {name}={value!r}")
    if value < 0:
        raise ValueError(f"budget cap must not be negative: {name}={value}")
    return int(value)


@dataclass(frozen=True, slots=True)
class AutonomyConfigEvent:
    """One recorded decision, as it will be reported back to the shell."""

    event_id: str
    enabled: bool
    allowed_start_hour: int
    allowed_end_hour: int
    request_count: int | None
    input_tokens: int | None
    output_tokens: int | None
    source_evidence_id: str | None
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "enabled": self.enabled,
            "allowed_start_hour": self.allowed_start_hour,
            "allowed_end_hour": self.allowed_end_hour,
            "request_count": self.request_count,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "source_evidence_id": self.source_evidence_id,
            "created_at": self.created_at,
        }


@dataclass(frozen=True, slots=True)
class EffectiveAutonomyConfig:
    """The policy and budget actually in force after folding the ledger."""

    policy: AutonomyPolicy
    budget: BudgetLimits
    last_event: AutonomyConfigEvent | None


class AutonomyConfigStore:
    """Records autonomy decisions and folds them into the effective policy."""

    def __init__(self, engine: AsyncEngine, *, clock: Clock | None = None) -> None:
        self._engine = engine
        self._clock = clock or SystemClock()

    async def record(
        self,
        *,
        enabled: bool,
        allowed_start_hour: int | None = None,
        allowed_end_hour: int | None = None,
        request_count: int | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        source_evidence_id: str | None = None,
    ) -> AutonomyConfigEvent:
        """Append one decision. Values here are already validated by the caller.

        Hours and budget are written as given; ``None`` budget dimensions mean
        "unchanged" when the ledger is folded (see the migration docstring for
        why that is safer than treating ``None`` as "unbounded").
        """

        event_id = str(uuid.uuid4())
        created_at = self._clock.now().isoformat()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO autonomy_config_events
                        (event_id, enabled, allowed_start_hour, allowed_end_hour,
                         request_count, input_tokens, output_tokens,
                         source_evidence_id, created_at)
                    VALUES (:eid, :enabled, :start, :end,
                            :requests, :input, :output, :evidence, :ts)
                    """
                ),
                {
                    "eid": event_id,
                    "enabled": 1 if enabled else 0,
                    "start": allowed_start_hour,
                    "end": allowed_end_hour,
                    "requests": request_count,
                    "input": input_tokens,
                    "output": output_tokens,
                    "evidence": source_evidence_id,
                    "ts": created_at,
                },
            )
        return AutonomyConfigEvent(
            event_id=event_id,
            enabled=bool(enabled),
            allowed_start_hour=int(allowed_start_hour),
            allowed_end_hour=int(allowed_end_hour),
            request_count=request_count,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            source_evidence_id=source_evidence_id,
            created_at=created_at,
        )

    async def _events(self) -> list[AutonomyConfigEvent]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT event_id, enabled, allowed_start_hour, allowed_end_hour,
                               request_count, input_tokens, output_tokens,
                               source_evidence_id, created_at
                        FROM autonomy_config_events
                        ORDER BY rowid ASC
                        """
                    )
                )
            ).all()
        return [
            AutonomyConfigEvent(
                event_id=str(row[0]),
                enabled=bool(row[1]),
                allowed_start_hour=int(row[2]),
                allowed_end_hour=int(row[3]),
                request_count=row[4],
                input_tokens=row[5],
                output_tokens=row[6],
                source_evidence_id=row[7],
                created_at=str(row[8]),
            )
            for row in rows
        ]

    async def last_event(self) -> AutonomyConfigEvent | None:
        """The most recent decision, by insertion order — for the status view."""

        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT event_id, enabled, allowed_start_hour, allowed_end_hour,
                               request_count, input_tokens, output_tokens,
                               source_evidence_id, created_at
                        FROM autonomy_config_events
                        ORDER BY rowid DESC LIMIT 1
                        """
                    )
                )
            ).first()
        if row is None:
            return None
        return AutonomyConfigEvent(
            event_id=str(row[0]),
            enabled=bool(row[1]),
            allowed_start_hour=int(row[2]),
            allowed_end_hour=int(row[3]),
            request_count=row[4],
            input_tokens=row[5],
            output_tokens=row[6],
            source_evidence_id=row[7],
            created_at=str(row[8]),
        )

    async def effective(
        self,
        base_policy: AutonomyPolicy,
        base_budget: BudgetLimits,
    ) -> EffectiveAutonomyConfig:
        """Fold the ledger over the environment-derived starting point.

        Rowid order, not ``created_at``: two decisions in the same tick must
        resolve by insertion sequence, or "disable then enable" can read back as
        "enable then disable" depending on the clock. A ``None`` budget
        dimension inherits what is in force; a present one replaces it. The
        result is a *snapshot*, so callers can hold one immutable object that
        both the heartbeat and the diagnostic read -- the failure where a
        diagnostic re-reads configuration the runtime is not using is exactly
        what this shape exists to prevent.
        """

        policy = base_policy
        budget = base_budget
        last: AutonomyConfigEvent | None = None
        for event in await self._events():
            policy = AutonomyPolicy(
                enabled=event.enabled,
                allowed_start_hour=event.allowed_start_hour,
                allowed_end_hour=event.allowed_end_hour,
                max_steps_per_tick=policy.max_steps_per_tick,
                only_companion_projects=policy.only_companion_projects,
            )
            budget = BudgetLimits(
                request_count=(
                    event.request_count if event.request_count is not None else budget.request_count
                ),
                input_tokens=(
                    event.input_tokens if event.input_tokens is not None else budget.input_tokens
                ),
                output_tokens=(
                    event.output_tokens
                    if event.output_tokens is not None
                    else budget.output_tokens
                ),
            )
            last = event
        return EffectiveAutonomyConfig(policy=policy, budget=budget, last_event=last)


def heartbeat_should_run(env_enabled: bool, policy: AutonomyPolicy) -> bool:
    """Whether the tick loop should exist, given env and the effective policy.

    Either source may justify a heartbeat, for different reasons: the env flag
    is the operator's standing choice ("reminders should exist"), the ledger's
    latest decision is the user's last word ("she may act") which must survive a
    restart. Neither implies the other, and neither can turn spending on by
    itself -- that still requires ``AutonomyPolicy.enabled`` at tick time.
    """

    return bool(env_enabled) or bool(policy.enabled)
