"""The first real consumer of the turn observation bus (B3 follow-up).

B3 landed the shape (read-only, type-enforced, content-free) and stopped there:
`DEFAULT_TURN_OBSERVATIONS.subscribers` was empty, so nothing in the product
could answer "what did the last few turns actually do?". A bus with no subscribers
is a design, not a capability.

This module is the subscriber: a bounded, in-memory ring of the most recent turn
observations, surfaced on the diagnostic page. It answers a question that used to
require reading `runs.py` and guessing:

    did the last turn finish, how long did it take, how many stages ran, and
    did anything fail while observing it?

Why memory and not a table
--------------------------
A table would be a second durable account of a turn next to `evidence`, and
the two would drift. This is a *window* -- the last N turns, gone on restart --
and that is the honest scope of what it claims. If an audit trail is ever needed,
it deserves its own table with its own retention decision, not this ring.

Why a ring and not a list
-------------------------
A list on a long-running Core is an unbounded leak whose growth is invisible
until a user reports the app getting heavy. `maxlen` makes the bound structural.
"""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass
from typing import Any

from sora.runtime.turn_observation import (
    TurnObservation,
    TurnObservationBus,
    TurnOutcome,
)

#: How many turns the diagnostic window keeps. Small on purpose: the page shows
#: a recent window, and a bigger number would invite treating it as history.
DEFAULT_WINDOW = 20


@dataclass(frozen=True, slots=True)
class TurnSummary:
    """One finished turn, as the diagnostic page reads it."""

    run_id: str
    at_ms: float
    outcome: TurnOutcome | None
    stages: int
    counters: tuple[tuple[str, int], ...]
    #: sha256 of the stable system-prompt prefix the turn sent; "" when the
    #: turn published none. The window's reason to carry it: "was the prefix
    #: byte-stable across these turns?" must be answerable from the page,
    #: not only from CI (P0-1 runtime evidence).
    prefix_digest: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "at_ms": self.at_ms,
            "outcome": self.outcome,
            "stages": self.stages,
            "counters": dict(self.counters),
            "prefix_digest": self.prefix_digest,
        }


class TurnDiagnosticsWindow:
    """Bounded ring of recent turn outcomes, plus what the observer itself saw.

    Subscribing this to a bus is the whole point, so `subscribe_to` exists and
    is what production calls; constructing the object without subscribing would
    reproduce exactly the "shape with no consumer" problem B3 left behind.
    """

    def __init__(self, *, window: int = DEFAULT_WINDOW) -> None:
        if window <= 0:
            raise ValueError("the diagnostics window must keep at least one turn")
        self._recent: deque[TurnSummary] = deque(maxlen=window)
        # Observations are a broadcast (turn_begin, tool_result, ...); the window
        # summarises finished turns but still counts every moment it saw, so
        # "the bus is delivering but I am only interested in turn_end" is
        # visible rather than indistinguishable from "the bus is dead".
        self._moments: dict[str, int] = {}
        self._lock = threading.Lock()

    def __call__(self, observation: TurnObservation) -> None:
        """The observer signature: takes one observation, returns None."""

        with self._lock:
            self._moments[observation.moment] = self._moments.get(observation.moment, 0) + 1
            if observation.moment != "turn_end":
                return
            self._recent.append(
                TurnSummary(
                    run_id=observation.run_id,
                    at_ms=observation.at_ms,
                    outcome=observation.outcome,
                    stages=observation.counter("stages"),
                    counters=observation.counters,
                    prefix_digest=observation.prefix_digest,
                )
            )

    def subscribe_to(self, bus: TurnObservationBus, *, name: str = "diagnostics") -> None:
        bus.subscribe(name, self)

    def snapshot(self) -> dict[str, Any]:
        """A JSON-safe view for `diag.state`. Never raises."""

        with self._lock:
            recent = [entry.as_dict() for entry in reversed(self._recent)]
            moments = dict(sorted(self._moments.items()))
        return {
            "turns": recent,
            "turns_seen": len(recent),
            "moments": moments,
            "window": self._recent.maxlen or 0,
        }
