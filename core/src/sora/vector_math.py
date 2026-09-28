"""Small, fail-closed helpers for vectors crossing embedding boundaries."""

from __future__ import annotations

import math
from collections.abc import Sequence

_MAX_FLOAT32 = 3.4028234663852886e38


def finite_embedding_vector(value: object) -> list[float] | None:
    """Return a normalized finite float32-compatible vector, or ``None`."""
    if not isinstance(value, (list, tuple)) or not value:
        return None

    normalized: list[float] = []
    for component in value:
        if isinstance(component, bool) or not isinstance(component, (int, float)):
            return None
        try:
            number = float(component)
        except (OverflowError, TypeError, ValueError):
            return None
        if not math.isfinite(number) or abs(number) > _MAX_FLOAT32:
            return None
        normalized.append(number)
    return normalized


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    """Compute cosine similarity; malformed, mismatched, or non-finite vectors score zero."""
    if not left or len(left) != len(right):
        return 0.0
    try:
        if any(not math.isfinite(value) for value in left) or any(
            not math.isfinite(value) for value in right
        ):
            return 0.0
        left_norm = math.hypot(*left)
        right_norm = math.hypot(*right)
        if (
            not math.isfinite(left_norm)
            or not math.isfinite(right_norm)
            or left_norm == 0.0
            or right_norm == 0.0
        ):
            return 0.0
        score = sum(
            (a / left_norm) * (b / right_norm)
            for a, b in zip(left, right, strict=True)
        )
    except (OverflowError, TypeError, ValueError):
        return 0.0
    if not math.isfinite(score):
        return 0.0
    return max(-1.0, min(1.0, score))
