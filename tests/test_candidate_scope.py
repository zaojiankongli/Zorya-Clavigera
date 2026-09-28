from __future__ import annotations

import pytest

from sora.cognition.candidate_scope import VECTOR_RERANK_LIMIT, VectorCandidateScope
from sora.cognition.prefetch import (
    DEFAULT_PREFETCH_REGISTRY,
    EVALUATION_PREFETCH_REGISTRY,
    NEUTRAL_PREFETCH_POLICY,
    SALIENCE_AWARE_PREFETCH_POLICY,
    CandidatePrefetchOrderSpec,
    CandidatePrefetchRegistry,
    render_prefetch_order,
)


def test_lexical_scope_caps_and_records_the_primary_window() -> None:
    scope = VectorCandidateScope.lexical_top_k(
        ["a", "b", "a", "c", "d", "e", "f"],
        limit=50,
    )

    assert VECTOR_RERANK_LIMIT == 5
    assert scope.source == "lexical_top_k"
    assert scope.limit == 5
    assert scope.input_count == 6
    assert scope.candidate_ids == ("a", "b", "c", "d", "e")
    assert scope.as_trace() == {
        "source": "lexical_top_k",
        "limit": 5,
        "input_count": 6,
        "candidate_ids": ["a", "b", "c", "d", "e"],
    }


@pytest.mark.parametrize("bad_limit", [0, -1, True, "5"])
def test_lexical_scope_rejects_invalid_limits(bad_limit: object) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        VectorCandidateScope.lexical_top_k(["a"], limit=bad_limit)  # type: ignore[arg-type]


def test_prefetch_registry_supports_static_profiles_and_named_selection() -> None:
    registry = CandidatePrefetchRegistry.from_policies(
        (SALIENCE_AWARE_PREFETCH_POLICY,)
    )
    extended = registry.register(NEUTRAL_PREFETCH_POLICY)

    assert registry.select("salience_aware") is SALIENCE_AWARE_PREFETCH_POLICY
    assert extended.select("neutral") is NEUTRAL_PREFETCH_POLICY
    assert registry.contains(SALIENCE_AWARE_PREFETCH_POLICY)
    assert not registry.contains(NEUTRAL_PREFETCH_POLICY)
    with pytest.raises(ValueError, match="unknown candidate prefetch policy"):
        registry.select("not-registered")
    with pytest.raises(ValueError, match="policy names must be unique"):
        CandidatePrefetchRegistry.from_policies(
            (SALIENCE_AWARE_PREFETCH_POLICY, SALIENCE_AWARE_PREFETCH_POLICY)
        )


def test_production_registry_keeps_neutral_profile_evaluation_only() -> None:
    assert DEFAULT_PREFETCH_REGISTRY.select("salience_aware") is SALIENCE_AWARE_PREFETCH_POLICY
    with pytest.raises(ValueError, match="unknown candidate prefetch policy"):
        DEFAULT_PREFETCH_REGISTRY.select("neutral")
    assert EVALUATION_PREFETCH_REGISTRY.select("neutral") is NEUTRAL_PREFETCH_POLICY


def test_prefetch_registry_rejects_raw_sql_policy_results() -> None:
    class UnsafePolicy:
        name = "unsafe"

        def order_spec(
            self,
            route: str,
            *,
            time_ordered: bool,
            earliest: bool,
        ) -> str:
            return "a.id ASC; DROP TABLE assertions"

    with pytest.raises(ValueError, match="CandidatePrefetchOrderSpec"):
        CandidatePrefetchRegistry.from_policies((UnsafePolicy(),))  # type: ignore[arg-type]


def test_prefetch_renderer_owns_route_prefixes_and_typed_tie_break() -> None:
    neutral = render_prefetch_order(
        NEUTRAL_PREFETCH_POLICY,
        "entity_exact",
        time_ordered=False,
        earliest=False,
    )
    salient = render_prefetch_order(
        SALIENCE_AWARE_PREFETCH_POLICY,
        "entity_exact",
        time_ordered=False,
        earliest=False,
    )
    historical = render_prefetch_order(
        SALIENCE_AWARE_PREFETCH_POLICY,
        "user_predicate",
        time_ordered=True,
        earliest=True,
    )

    assert neutral.startswith("CASE WHEN lower(a.object) = :anchor THEN 0 ELSE 1 END, ")
    assert salient.startswith("CASE WHEN lower(a.object) = :anchor THEN 0 ELSE 1 END, ")
    assert "COALESCE(sal.level, 0) DESC" not in neutral
    assert "COALESCE(sal.level, 0) DESC" in salient
    assert historical.startswith("COALESCE(julianday(source_event.occurred_at)")
    assert isinstance(
        SALIENCE_AWARE_PREFETCH_POLICY.order_spec(
            "fts_literal",
            time_ordered=False,
            earliest=False,
        ),
        CandidatePrefetchOrderSpec,
    )
