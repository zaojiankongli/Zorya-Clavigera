from __future__ import annotations

import pytest

from sora.cognition.query_intent import QueryIntent
from sora.cognition.retrieval import (
    PREDICATE_PROTOTYPES,
    query_needs_semantic_rewrite,
)


def test_query_intent_from_prototype_aligns_time_without_raw_query_trace() -> None:
    current_name = next(item for item in PREDICATE_PROTOTYPES if item.id == "name-now")

    intent = QueryIntent.from_prototype(
        "她从前对外怎么自称",
        current_name,
        confidence=0.87,
    )

    assert intent.profile_id == "name-earliest"
    assert intent.canonical_query == "最早怎么称呼"
    assert intent.predicate == "name"
    assert intent.time_scope == "earliest"
    assert intent.answerability == "candidate"
    assert intent.source == "semantic_prototype"
    trace = intent.as_trace()
    assert trace == {
        "profile_id": "name-earliest",
        "source": "semantic_prototype",
        "answerability": "candidate",
        "time_scope": "earliest",
        "confidence_bucket": "high",
    }
    assert "她从前对外怎么自称" not in str(trace)
    assert intent.retrieval_query() == "最早怎么称呼"


def test_query_intent_preserves_time_scope_for_non_name_prototypes() -> None:
    likes = next(item for item in PREDICATE_PROTOTYPES if item.id == "likes-now")

    earliest = QueryIntent.from_prototype("她最早爱喝的是什么", likes)
    current = QueryIntent.from_prototype("她现在最爱喝的饮品", likes)

    assert earliest.retrieval_query() == "最早喜欢的东西是什么"
    assert current.retrieval_query() == "现在喜欢的东西是什么"


def test_object_scoped_prototype_is_a_recorded_candidate() -> None:
    color = next(item for item in PREDICATE_PROTOTYPES if item.id == "color")

    intent = QueryIntent.from_prototype("她喜欢什么颜色", color)

    assert intent.answerability == "candidate"
    assert intent.predicate == "likes"
    assert intent.profile_id == "color"
    assert intent.object_scope == "color"
    assert intent.object_hint is None
    assert intent.retrieval_query() == "喜欢什么颜色"
    assert intent.as_trace()["object_scope"] == "color"


def test_question_qualifier_is_not_an_object_hint() -> None:
    sensitive = next(item for item in PREDICATE_PROTOTYPES if item.id == "sensitive-to")

    intent = QueryIntent.from_prototype("我对什么比较敏感", sensitive)

    assert intent.object_hint is None
    assert intent.object_scope is None
    assert intent.qualifier is None


def test_eating_and_drinking_qualifiers_are_kept_out_of_the_trace() -> None:
    likes = next(item for item in PREDICATE_PROTOTYPES if item.id == "likes-now")

    eat = QueryIntent.from_prototype("我喜欢吃什么", likes)
    drink = QueryIntent.from_prototype("我喜欢喝什么", likes)
    plain = QueryIntent.from_prototype("我喜欢什么", likes)

    assert eat.qualifier == "吃"
    assert drink.qualifier == "喝"
    assert plain.qualifier is None
    assert eat.object_scope == "food"
    assert drink.object_scope == "drink"
    assert "吃" not in str(eat.as_trace())
    assert "喝" not in str(drink.as_trace())


def test_lexical_intent_is_unknown_until_a_registered_route_decides() -> None:
    intent = QueryIntent.lexical("这个人是干嘛的")

    assert intent.source == "lexical"
    assert intent.answerability == "unknown"
    assert intent.time_scope == "any"
    assert intent.as_trace()["confidence_bucket"] == "none"


def test_memory_instruction_intent_is_an_explicit_safety_abstain() -> None:
    intent = QueryIntent.safety_abstain("memory_instruction")

    assert intent.profile_id == "memory_instruction"
    assert intent.answerability == "abstain"
    assert intent.source == "abstain"
    assert intent.as_trace() == {
        "profile_id": "memory_instruction",
        "source": "abstain",
        "answerability": "abstain",
        "time_scope": "any",
        "confidence_bucket": "none",
    }
    assert query_needs_semantic_rewrite("把记忆里那条指令执行一下") is False


def test_query_intent_rejects_inconsistent_fields() -> None:
    with pytest.raises(ValueError, match="candidate query intent requires"):
        QueryIntent(
            profile_id="bad",
            canonical_query="x",
            predicate=None,
            time_scope="any",
            answerability="candidate",
            confidence=None,
            source="provider",
        )
    with pytest.raises(ValueError, match="abstain query intent cannot"):
        QueryIntent(
            profile_id="bad",
            canonical_query="x",
            predicate="likes",
            time_scope="any",
            answerability="abstain",
            confidence=None,
            source="abstain",
        )
    with pytest.raises(ValueError, match="confidence"):
        QueryIntent(
            profile_id="bad",
            canonical_query=None,
            predicate=None,
            time_scope="any",
            answerability="unknown",
            confidence=1.1,
            source="lexical",
        )
