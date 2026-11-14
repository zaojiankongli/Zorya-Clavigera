"""Static, injectable retrieval ranking signals.

Signals order candidates only after hard relevance/safety eligibility and lexical
relevance have been established. They never change fact confidence or invent a
fact. Add new signal implementations to the explicit default tuple or inject an
allow-listed tuple when assembling ``CognitionStore``.
"""

from __future__ import annotations

import math
import time as time_mod
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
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


class MemoryStrengthRanker:
    """ACT-R 形态的提取加固：次数对数增长，真实时间对数衰减。

    锚点是最近一次被选入上下文的时间。从未被选中的断言得 0（中性）：
    它们的先后由既有的事件时间 tie-break 决定，强度不重复造一个
    创建时间排序（test_tied_candidates_are_ordered_by_event_recency）。
    衰减在评分时现算，不需要后台任务；now 可注入，测试用固定时钟。

    时钟在一次排序里只读一次：同一批被选中的断言共享同一个
    ``last_selected_at``（写在一个事务里），逐条现读时钟会让它们的强度
    相差纳秒级，于是先后由「谁先被评分」决定。实测同一份数据连续两次
    检索有约 10% 的概率给出不同顺序（output/probe-retrieval-order.py）。
    """

    name = "memory_strength"

    #: 同一个时钟读数在这个窗口内复用。一次排序是毫秒级的，而衰减尺度是小时，
    #: 所以这个窗口不影响任何真实读数，只消除纳秒抖动。
    CLOCK_WINDOW_SECONDS = 2.0

    def __init__(
        self,
        *,
        decay: float = 0.5,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if decay <= 0 or not math.isfinite(decay):
            raise ValueError("decay must be a positive finite number")
        self._decay = decay
        # An injected clock is the caller's business: read it every time so a
        # test that advances it between calls sees the advance.
        self._injected = now is not None
        self._now = now if now is not None else (lambda: datetime.now(UTC))
        self._snapshot: tuple[float, datetime] | None = None

    def _reading(self) -> datetime:
        if self._injected:
            return self._now()
        monotonic = time_mod.monotonic()
        if self._snapshot is None or monotonic - self._snapshot[0] > self.CLOCK_WINDOW_SECONDS:
            self._snapshot = (monotonic, self._now())
        return self._snapshot[1]

    def score(self, assertion: Assertion) -> float:
        if assertion.last_selected_at is None or assertion.selected_count <= 0:
            return 0.0
        parsed = datetime.fromisoformat(assertion.last_selected_at)
        # 库里的时间一律按 UTC 书写；历史行与测试夹具里有不带时区的写法，
        # 语义同样是 UTC，补齐而不是崩溃。
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        age_hours = max(
            0.0,
            (self._reading() - parsed).total_seconds() / 3600.0,
        )
        return math.log1p(assertion.selected_count) - self._decay * math.log1p(age_hours)


DEFAULT_RANKING_REGISTRY = RankingSignalRegistry(
    (ExplicitImportanceRanker(), MemoryStrengthRanker())
)
DEFAULT_RANKING_SIGNALS = DEFAULT_RANKING_REGISTRY.signals


def fuse_ranked_assertions(
    primary: Sequence[Assertion],
    secondary: Sequence[Assertion],
    *,
    ranking_signals: tuple[RankingSignal, ...] = DEFAULT_RANKING_SIGNALS,
    rrf_k: int = 60,
    allow_secondary_only: bool = False,
) -> list[Assertion]:
    """Fuse a permitted primary list with a bounded secondary ranking.

    The primary list is the policy-checked candidate set. By default secondary
    candidates cannot add facts: the vector index only reorders a window the
    lexical policy already approved. ``allow_secondary_only`` is the one declared
    exception, and it belongs to the caller that ran the secondary source through
    its own eligibility gates -- the independent vector recall path, where a
    paraphrase has no lexical window to reorder at all. Reciprocal-rank fusion
    combines the two rank positions without adding incompatible raw scores;
    registered business signals (such as explicit importance) only break
    fused-rank ties.
    """
    if rrf_k < 1:
        raise ValueError("rrf_k must be positive")
    ranking_signals = validate_ranking_signals(ranking_signals)

    candidates: dict[str, Assertion] = {}
    for assertion in primary:
        candidates.setdefault(assertion.id, assertion)
    if allow_secondary_only:
        for assertion in secondary:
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
