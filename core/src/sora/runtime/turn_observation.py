"""Read-only observation points for a turn (B3).

What this is for
----------------
AstrBot's hook system lets a plugin watch a turn (`on_agent_begin`,
`on_llm_tool_respond`, `after_message_sent`) AND rewrite it (change the
system prompt, change the output chain). The watching half is what this module
takes: today those observations exist only as scattered `logger.debug` calls
down the failure paths of `runtime/runs.py` -- a successful turn leaves the
only durable trace as `evidence` rows written from the tool runtime, so
"what happened in this turn, in order" is answerable only by reading the code.

The rewriting half is deliberately absent, and absent in a way the type checker
enforces rather than a convention a reviewer enforces: an observer receives a
frozen dataclass of CONTENT-FREE fields and returns `None`. There is no
parameter to mutate and no value to return, so "an observer changed the turn"
is not a bug that can be written by accident -- it does not type-check.

Why content-free
----------------
Not squeamishness. The observation is the thing that gets logged, so anything
in it is one `logger.info` away from a prompt, a private thought, or a secret.
TurnObservation therefore carries ids, enums, counts and *durations*, and
`tests/test_turn_observation.py` pins that by refusing an observation whose
fields are untyped containers (`dict[str, Any]`); free text inside a typed
`str` field is the publisher's responsibility, not the type's. A future need that
genuinely requires content needs a new typed field with its own decision recorded --
not a dict[str, Any] escape.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

logger = logging.getLogger(__name__)

#: Which moment of a turn an observation describes. Closed on purpose: an open
#: string would let two call sites name the same moment differently and nobody
#: would notice until a log query came back empty.
TurnMoment = Literal[
    "turn_begin",
    "model_request",
    "tool_result",
    "turn_end",
]

#: Terminal states, matching RuntimeTimingOutcome so the two traces agree on
#: vocabulary instead of needing a translation table.
TurnOutcome = Literal["complete", "cancelled", "error", "unknown"]


@dataclass(frozen=True, slots=True)
class TurnObservation:
    """One content-free fact about a turn.

    Frozen and slotted: an observer that tries `observation.x = ...` gets an
    error instead of quietly rewriting what a later observer sees. This is the
    same reason the fields are typed rather than dict[str, Any].
    """

    moment: TurnMoment
    run_id: str
    conversation_id: str | None = None
    #: Milliseconds since the turn began. Relative, so two observations from one
    #: turn are comparable and the absolute clock is not recorded.
    at_ms: float = 0.0
    #: The stage this describes, when the moment is about one (tool_result names
    #: the tool; model_request names the profile).
    subject: str = ""
    outcome: TurnOutcome | None = None
    #: Counts only -- tokens, retries, candidates. Never text.
    counters: tuple[tuple[str, int], ...] = ()
    #: Closed-vocabulary annotations, e.g. ("hidden_by_capability_gate",).
    #: A tuple, not a set, so an observation hashes and compares stably.
    annotations: tuple[str, ...] = ()
    #: sha256 hex digest of the stable system-prompt prefix this turn sent, ""
    #: when the turn published none. A DIGEST, not the prefix: the bus stays
    #: content-free (the persona text is not recoverable from it), while two
    #: turns of one conversation can be compared for byte stability. The
    #: closed-vocabulary rule is enforced by the publisher, which only ever
    #: fills this from a hashlib hexdigest.
    prefix_digest: str = ""

    def counter(self, name: str) -> int:
        """Read one counter, 0 when absent (so callers do not branch on None)."""

        for key, value in self.counters:
            if key == name:
                return value
        return 0


@runtime_checkable
class TurnObserver(Protocol):
    """What an observer is allowed to be.

    `__call__` returns None. That is the whole type-level guarantee: there
    is no channel for an observer to hand back a modified prompt, message or
    tool result, so the "rewrite the turn" half of AstrBot's hooks cannot be
    reintroduced without changing this signature -- which a test pins.
    """

    def __call__(self, observation: TurnObservation) -> None: ...


class TurnObservationBus:
    """Fan one observation out to every subscriber, never failing the turn.

    Fail-soft matches runtime/runs.py::_publish_timing_trace and
    application/activity_execution.py::_observe_success: a broken observer is a
    defect in the observer, and observability must not change the outcome of the
    turn it was watching. A failure is logged under the observer's name so the
    defect is findable, and the remaining observers still run -- one bad
    subscriber must not blind the others.
    """

    def __init__(self) -> None:
        self._observers: list[tuple[str, TurnObserver]] = []
        self._failures: dict[str, int] = {}

    def subscribe(self, name: str, observer: TurnObserver) -> None:
        """Add one named observer. Names are for the failure log, not routing.

        Re-subscribing the same name REPLACES rather than raises, and that is a
        correctness requirement, not a convenience: the default bus is a
        process-wide object, while a Core can be composed more than once in one
        process (a vault unlock composes a new core context; tests do it dozens
        of times). Raising made the second composition fail at startup with
        "already subscribed", which then surfaced as sixteen unrelated
        vault/conversion failures three screens away from the cause.

        Replacing is the safe direction: the newest window is the live one, and
        a stale subscriber from a torn-down context must not keep receiving
        observations it will never show anyone.
        """

        if not name:
            raise ValueError("a turn observer needs a name, or its failures are anonymous")
        self._observers = [
            (existing, observer if existing == name else kept)
            for existing, kept in self._observers
        ]
        if not any(existing == name for existing, _ in self._observers):
            self._observers.append((name, observer))
        self._failures.pop(name, None)

    @property
    def subscribers(self) -> tuple[str, ...]:
        return tuple(name for name, _ in self._observers)

    def failure_count(self, name: str) -> int:
        """How many times one observer raised. Read by tests and the diag surface."""

        return self._failures.get(name, 0)

    def publish(self, observation: TurnObservation) -> None:
        """Deliver to every subscriber. Never raises."""

        for name, observer in self._observers:
            try:
                observer(observation)
            except Exception:  # noqa: BLE001 - observability must not fail a turn
                self._failures[name] = self._failures.get(name, 0) + 1
                logger.warning("turn observer %s raised", name, exc_info=True)


#: Process-wide default bus.
DEFAULT_TURN_OBSERVATIONS = TurnObservationBus()


def publish_turn_observation(
    moment: TurnMoment,
    *,
    run_id: str,
    conversation_id: str | None = None,
    at_ms: float = 0.0,
    subject: str = "",
    outcome: TurnOutcome | None = None,
    counters: dict[str, int] | None = None,
    annotations: tuple[str, ...] = (),
    prefix_digest: str = "",
    bus: TurnObservationBus | None = None,
) -> None:
    """Build and publish one observation.

    The CONSTRUCTION is guarded: a payload that the frozen dataclass rejects
    (TypeError/ValueError) is dropped here, before any observer runs. The
    argument expressions themselves are evaluated by the caller, so a
    TypeError raised while evaluating them happens in caller code, not here.
    """

    target = bus if bus is not None else DEFAULT_TURN_OBSERVATIONS
    try:
        observation = TurnObservation(
            moment=moment,
            run_id=run_id,
            conversation_id=conversation_id,
            at_ms=at_ms,
            subject=subject,
            outcome=outcome,
            counters=tuple(sorted((counters or {}).items())),
            annotations=annotations,
            prefix_digest=prefix_digest,
        )
    except (TypeError, ValueError) as exc:
        # 观测失败要可被发现（模块 docstring 的同一条纪律）：调用方传了类型
        # 不对的 counters/annotations 时，静默 return 会让整条观测凭空消失。
        logging.getLogger(__name__).warning("turn observation dropped: %s", exc)
        return
    target.publish(observation)
