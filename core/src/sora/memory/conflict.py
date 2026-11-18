from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ConflictKind(StrEnum):
    ADD = "add"
    REINFORCE = "reinforce"
    REFINE = "refine"
    SUPERSEDE = "supersede"
    CONTRADICT = "contradict"
    RETRACT = "retract"
    NOOP = "noop"


@dataclass(frozen=True, slots=True)
class ConflictDecision:
    kind: str
    write: bool
    supersede: bool
    reason: str


def classify(
    *,
    new_value: str,
    old_value: str | None,
    new_confidence: float,
    old_confidence: float,
    new_occurred_at: str | None = None,
    old_occurred_at: str | None = None,
) -> ConflictDecision:
    if old_value is None:
        return ConflictDecision(ConflictKind.ADD.value, True, False, "no_previous")
    if new_value == old_value:
        return ConflictDecision(ConflictKind.REINFORCE.value, False, False, "same_value")
    if new_value and old_value and (new_value in old_value or old_value in new_value):
        return ConflictDecision(ConflictKind.REFINE.value, True, True, "more_specific")
    if (
        new_occurred_at
        and old_occurred_at
        and new_occurred_at < old_occurred_at
    ):
        return ConflictDecision(ConflictKind.NOOP.value, False, False, "late_fact")
    if new_confidence > old_confidence:
        return ConflictDecision(
            ConflictKind.SUPERSEDE.value, True, True, "higher_confidence"
        )
    if new_confidence == old_confidence:
        return ConflictDecision(
            ConflictKind.CONTRADICT.value, True, False, "equal_confidence"
        )
    return ConflictDecision(ConflictKind.NOOP.value, False, False, "lower_confidence")


def retraction() -> ConflictDecision:
    return ConflictDecision(ConflictKind.RETRACT.value, True, True, "user_retraction")