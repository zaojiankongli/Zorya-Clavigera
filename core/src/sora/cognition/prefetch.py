from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal, Protocol

CandidateRoute = Literal["entity_exact", "fts_literal", "user_predicate"]


@dataclass(frozen=True, slots=True)
class CandidatePrefetchOrderSpec:
    """Typed tie-break choice; retrieval owns the SQL route prefixes."""

    prefer_salience: bool

    def __post_init__(self) -> None:
        if not isinstance(self.prefer_salience, bool):
            raise ValueError("prefer_salience must be a boolean")


class CandidatePrefetchPolicy(Protocol):
    """Static SQL ordering policy for bounded route candidate reads.

    This seam affects only which rows enter a route's bounded pool. It does not
    own hard filters, query eligibility, or the later in-memory RankingSignal
    stages. Policies return a typed tie-break specification; retrieval renders
    the fixed SQL route prefixes and never accepts policy-provided SQL.
    """

    name: str

    def order_spec(
        self,
        route: CandidateRoute,
        *,
        time_ordered: bool,
        earliest: bool,
    ) -> CandidatePrefetchOrderSpec: ...


def validate_prefetch_policies(
    policies: Iterable[CandidatePrefetchPolicy],
) -> tuple[CandidatePrefetchPolicy, ...]:
    normalized = tuple(policies)
    names: list[str] = []
    for policy in normalized:
        name = getattr(policy, "name", None)
        if not isinstance(name, str) or not name.strip():
            raise ValueError("candidate prefetch policy names must be non-empty")
        if not callable(getattr(policy, "order_spec", None)):
            raise ValueError(f"candidate prefetch policy {name!r} must provide order_spec()")
        for route in ("entity_exact", "fts_literal", "user_predicate"):
            for time_ordered in (False, True):
                for earliest in (False, True):
                    spec = policy.order_spec(
                        route,
                        time_ordered=time_ordered,
                        earliest=earliest,
                    )
                    if not isinstance(spec, CandidatePrefetchOrderSpec):
                        raise ValueError(
                            f"candidate prefetch policy {name!r} must return "
                            "CandidatePrefetchOrderSpec"
                        )
        names.append(name)
    if len(names) != len(set(names)):
        raise ValueError("candidate prefetch policy names must be unique")
    return normalized


class _SalienceAwarePrefetch:
    name = "salience_aware"

    def order_spec(
        self,
        route: CandidateRoute,
        *,
        time_ordered: bool,
        earliest: bool,
    ) -> CandidatePrefetchOrderSpec:
        _validate_route(route)
        return CandidatePrefetchOrderSpec(prefer_salience=True)


class _NeutralPrefetch:
    """Counterfactual prefetch order retaining relevance/time tie-breaks."""

    name = "neutral"

    def order_spec(
        self,
        route: CandidateRoute,
        *,
        time_ordered: bool,
        earliest: bool,
    ) -> CandidatePrefetchOrderSpec:
        _validate_route(route)
        return CandidatePrefetchOrderSpec(prefer_salience=False)


def _validate_route(route: CandidateRoute) -> None:
    if route not in {"entity_exact", "fts_literal", "user_predicate"}:
        raise ValueError(f"unknown candidate route: {route}")


def render_prefetch_order(
    policy: CandidatePrefetchPolicy,
    route: CandidateRoute,
    *,
    time_ordered: bool,
    earliest: bool,
) -> str:
    """Render fixed route SQL from a typed, registered policy specification."""

    spec = policy.order_spec(
        route,
        time_ordered=time_ordered,
        earliest=earliest,
    )
    if not isinstance(spec, CandidatePrefetchOrderSpec):
        raise ValueError("candidate prefetch policy returned an invalid order spec")
    salience = "COALESCE(sal.level, 0) DESC, " if spec.prefer_salience else ""
    if route == "entity_exact":
        return (
            "CASE WHEN lower(a.object) = :anchor THEN 0 ELSE 1 END, "
            f"{salience}a.confidence DESC, a.id ASC"
        )
    if route == "fts_literal":
        return f"fts_rank ASC, {salience}a.id ASC"
    if route == "user_predicate":
        if earliest:
            return (
                "COALESCE(julianday(source_event.occurred_at), "
                "julianday(source_event.recorded_at), julianday(a.created_at)) ASC, "
                "source_event.recorded_at ASC, a.id ASC"
            )
        if time_ordered:
            return (
                "COALESCE(julianday(source_event.occurred_at), "
                "julianday(source_event.recorded_at), julianday(a.created_at)) DESC, "
                "source_event.recorded_at DESC, a.id ASC"
            )
        return f"{salience}a.updated_at ASC, a.id ASC"
    raise ValueError(f"unknown candidate route: {route}")


@dataclass(frozen=True, slots=True)
class CandidatePrefetchRegistry:
    """Static, injectable route-order profile; never loads SQL from user paths."""

    policies: tuple[CandidatePrefetchPolicy, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "policies", validate_prefetch_policies(self.policies))

    @classmethod
    def from_policies(
        cls, policies: Iterable[CandidatePrefetchPolicy]
    ) -> CandidatePrefetchRegistry:
        return cls(tuple(policies))

    def register(
        self, policy: CandidatePrefetchPolicy
    ) -> CandidatePrefetchRegistry:
        return type(self)(self.policies + (policy,))

    def select(self, name: str) -> CandidatePrefetchPolicy:
        for policy in self.policies:
            if policy.name == name:
                return policy
        raise ValueError(f"unknown candidate prefetch policy: {name}")

    def contains(self, policy: CandidatePrefetchPolicy) -> bool:
        return any(policy is registered for registered in self.policies)


SALIENCE_AWARE_PREFETCH_POLICY: CandidatePrefetchPolicy = _SalienceAwarePrefetch()
NEUTRAL_PREFETCH_POLICY: CandidatePrefetchPolicy = _NeutralPrefetch()
DEFAULT_PREFETCH_REGISTRY = CandidatePrefetchRegistry(
    (SALIENCE_AWARE_PREFETCH_POLICY,)
)
EVALUATION_PREFETCH_REGISTRY = DEFAULT_PREFETCH_REGISTRY.register(
    NEUTRAL_PREFETCH_POLICY
)
