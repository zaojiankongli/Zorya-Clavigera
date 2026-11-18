from __future__ import annotations

from dataclasses import dataclass

_SALIENCE_WEIGHTS: dict[str, float] = {
    "user_emphasis": 0.22,
    "arousal": 0.18,
    "repetition": 0.16,
    "relationship": 0.14,
    "commitment": 0.12,
    "novelty": 0.08,
    "goal": 0.06,
    "routine": -0.10,
}

REMEMBER_THRESHOLD = 0.65
BUFFER_THRESHOLD = 0.35
EVIDENCE_THRESHOLD = 0.15


@dataclass(frozen=True, slots=True)
class SalienceFactors:
    user_emphasis: float = 0.0
    arousal: float = 0.0
    repetition: float = 0.0
    relationship: float = 0.0
    commitment: float = 0.0
    novelty: float = 0.0
    goal: float = 0.0
    routine: float = 0.0


def score(factors: SalienceFactors) -> float:
    total = 0.0
    for name, weight in _SALIENCE_WEIGHTS.items():
        value = float(getattr(factors, name))
        if not 0.0 <= value <= 1.0:
            raise ValueError(f"factor {name} must be between 0 and 1")
        total += weight * value
    return min(1.0, max(0.0, total))


def bucket(value: float) -> str:
    if not 0.0 <= value <= 1.0:
        raise ValueError("salience must be between 0 and 1")
    if value >= REMEMBER_THRESHOLD:
        return "remember"
    if value >= BUFFER_THRESHOLD:
        return "buffer"
    if value >= EVIDENCE_THRESHOLD:
        return "evidence"
    return "drop"