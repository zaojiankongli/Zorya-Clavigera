"""Static, injectable retrieval ranking signals.

Signals order candidates only after hard relevance/safety eligibility and lexical
relevance have been established. They never change fact confidence or invent a
fact. Add new signal implementations to the explicit default tuple or inject an
allow-listed tuple when assembling ``CognitionStore``.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from sora.cognition.store import Assertion


class RankingSignal(Protocol):
    name: str

    def score(self, assertion: Assertion) -> float: ...


def validate_ranking_signals(
    signals: Iterable[RankingSignal],
) -> tuple[RankingSignal, ...]:
    """Normalize an explicitly assembled signal set at one runtime seam."""

    normalized = tuple(signals)
    names: list[str] = []
    for signal in normalized:
        name = getattr(signal, "name", None)
        if not isinstance(name, str) or not name.strip():
            raise ValueError("ranking signal names must be non-empty")
        if not callable(getattr(signal, "score", None)):
            raise ValueError(f"ranking signal {name!r} must provide score()")
        names.append(name)
    if len(names) != len(set(names)):
        raise ValueError("ranking signal names must be unique")
    return normalized


@dataclass(frozen=True, slots=True)
class RankingSignalRegistry:
    """Static, injectable ranking profile; never loads code from user paths."""

    signals: tuple[RankingSignal, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "signals", validate_ranking_signals(self.signals))

    @classmethod
    def from_signals(cls, signals: Iterable[RankingSignal]) -> RankingSignalRegistry:
        return cls(tuple(signals))

    def register(self, signal: RankingSignal) -> RankingSignalRegistry:
        """Return a new profile without mutating the assembled profile."""

        return type(self)(self.signals + (signal,))

    def select(self, names: Sequence[str] | None = None) -> tuple[RankingSignal, ...]:
        """Select a named allow-listed subset while preserving requested order."""

        if names is None:
            return self.signals
        requested = tuple(names)
        if len(requested) != len(set(requested)):
            raise ValueError("ranking signal names must be unique")
        by_name = {signal.name: signal for signal in self.signals}
        unknown = [name for name in requested if name not in by_name]
        if unknown:
            raise ValueError(f"unknown ranking signal: {unknown[0]}")
        return tuple(by_name[name] for name in requested)


class ExplicitImportanceRanker:
    name = "explicit_importance"

    def score(self, assertion: Assertion) -> float:
        return float(assertion.importance_level)


DEFAULT_RANKING_REGISTRY = RankingSignalRegistry((ExplicitImportanceRanker(),))
DEFAULT_RANKING_SIGNALS = DEFAULT_RANKING_REGISTRY.signals


def fuse_ranked_assertions(
    primary: Sequence[Assertion],
    secondary: Sequence[Assertion],
    *,
    ranking_signals: tuple[RankingSignal, ...] = DEFAULT_RANKING_SIGNALS,
    rrf_k: int = 60,
) -> list[Assertion]:
    """Fuse a permitted primary list with a bounded secondary ranking.

    The primary list is the policy-checked candidate set. Secondary candidates
    cannot add facts. Reciprocal-rank fusion combines lexical and vector rank
    positions without adding incompatible raw scores; registered business
    signals (such as explicit importance) only break fused-rank ties.
    """
    if rrf_k < 1:
        raise ValueError("rrf_k must be positive")
    ranking_signals = validate_ranking_signals(ranking_signals)

    candidates: dict[str, Assertion] = {}
    for assertion in primary:
        candidates.setdefault(assertion.id, assertion)
    if not candidates:
        return []

    ranks: dict[str, list[int]] = {assertion_id: [] for assertion_id in candidates}
    for ranked in (primary, secondary):
        seen: set[str] = set()
        for position, assertion in enumerate(ranked, start=1):
            if assertion.id in ranks and assertion.id not in seen:
                ranks[assertion.id].append(position)
                seen.add(assertion.id)

    def sort_key(assertion: Assertion) -> tuple[float | str, ...]:
        fused_score = sum(1.0 / (rrf_k + rank) for rank in ranks[assertion.id])
        signal_scores = tuple(float(signal.score(assertion)) for signal in ranking_signals)
        if any(not math.isfinite(score) for score in signal_scores):
            raise ValueError("ranking signals must return finite scores")
        return (
            -fused_score,
            *(-score for score in signal_scores),
            -assertion.confidence,
            assertion.id,
        )

    return sorted(candidates.values(), key=sort_key)
