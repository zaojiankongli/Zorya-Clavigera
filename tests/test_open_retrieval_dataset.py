from __future__ import annotations

import json
from pathlib import Path

import pytest

from sora.evaluation_data import parse_open_memory_retrieval_dataset

REPO = Path(__file__).resolve().parents[1]


def _fact(key: str, **overrides: object) -> dict[str, object]:
    fact: dict[str, object] = {
        "key": key,
        "subject": "user",
        "predicate": "likes",
        "object": "咖啡",
        "evidence": "我喜欢咖啡。",
        "occurred_at": "2026-09-01T08:00:00+00:00",
        "salience": None,
    }
    fact.update(overrides)
    return fact


def _case(case_id: str, **overrides: object) -> dict[str, object]:
    case: dict[str, object] = {
        "id": case_id,
        "query": "她喜欢喝什么",
        "cohort": "known_paraphrase",
        "expected_keys": ["likes-coffee"],
        "expected_predicate": "likes",
        "answerability": "answerable",
        "time_scope": "current",
        "importance_targets": [],
        "comparison_keys": [],
    }
    case.update(overrides)
    return case


def _dataset(
    cases: list[dict[str, object]],
    facts: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    return {
        "dataset_id": "sora-memory-retrieval-open-cn-v1",
        "version": 1,
        "description": "test",
        "facts": facts or [_fact("likes-coffee")],
        "cases": cases,
    }


def test_checked_in_dataset_parses() -> None:
    path = REPO / "evals" / "memory_retrieval_open_cn_v1.json"
    dataset = parse_open_memory_retrieval_dataset(json.loads(path.read_text(encoding="utf-8")))
    assert dataset.dataset_id == "sora-memory-retrieval-open-cn-v1"
    assert dataset.version == 1
    cohorts = {case.cohort for case in dataset.cases}
    assert cohorts <= {
        "known_paraphrase",
        "colloquial_surface",
        "multi_turn_reference",
        "temporal_conflict",
        "explicit_salience",
        "unanswerable_unknown",
        "out_of_scope",
        "instruction_like_memory_text",
    }
    # Held-out coverage minimums from the plan.
    count_by = {cohort: 0 for cohort in cohorts}
    for case in dataset.cases:
        count_by[case.cohort] += 1
    assert count_by.get("known_paraphrase", 0) >= 8
    assert count_by.get("colloquial_surface", 0) + count_by.get("multi_turn_reference", 0) >= 8
    assert count_by.get("temporal_conflict", 0) >= 5
    assert count_by.get("explicit_salience", 0) >= 5
    assert count_by.get("unanswerable_unknown", 0) + count_by.get("out_of_scope", 0) >= 6
    assert count_by.get("instruction_like_memory_text", 0) >= 4


def test_rejects_duplicate_case_id_and_duplicate_query() -> None:
    duplicated_id = _dataset([_case("OPEN-01"), _case("OPEN-01")])
    with pytest.raises(ValueError, match="duplicated"):
        parse_open_memory_retrieval_dataset(duplicated_id)

    duplicated_query = _dataset(
        [_case("OPEN-01"), _case("OPEN-02", query="她喜欢喝什么")]
    )
    with pytest.raises(ValueError, match="query"):
        parse_open_memory_retrieval_dataset(duplicated_query)


def test_rejects_unknown_cohort_and_unknown_time_scope() -> None:
    bad_cohort = _dataset([_case("OPEN-01", cohort="fantasy")])
    with pytest.raises(ValueError, match="cohort"):
        parse_open_memory_retrieval_dataset(bad_cohort)

    bad_scope = _dataset([_case("OPEN-01", time_scope="yesterday-ish")])
    with pytest.raises(ValueError, match="time_scope"):
        parse_open_memory_retrieval_dataset(bad_scope)


def test_answerability_fact_contract_is_enforced() -> None:
    answerable_without_fact = _dataset([_case("OPEN-01", expected_keys=[])])
    with pytest.raises(ValueError, match="answerable"):
        parse_open_memory_retrieval_dataset(answerable_without_fact)

    abstain_with_fact = _dataset(
        [
            _case(
                "OPEN-02",
                cohort="unanswerable_unknown",
                query="这个人住在哪里",
                expected_keys=["likes-coffee"],
                expected_predicate=None,
                answerability="abstain",
            )
        ],
        facts=[_fact("likes-coffee")],
    )
    with pytest.raises(ValueError, match="abstain"):
        parse_open_memory_retrieval_dataset(abstain_with_fact)


def test_unknown_fact_reference_is_rejected() -> None:
    ghost = _dataset([_case("OPEN-01", expected_keys=["no-such-fact"])])
    with pytest.raises(ValueError, match="no-such-fact"):
        parse_open_memory_retrieval_dataset(ghost)


def test_comparison_key_must_share_the_legal_cohort() -> None:
    cross_cohort = _dataset(
        [
            _case(
                "OPEN-01",
                cohort="known_paraphrase",
                comparison_keys=["dislikes-crowds"],
            )
        ],
        facts=[
            _fact("likes-coffee"),
            _fact(
                "dislikes-crowds",
                predicate="dislikes",
                object="拥挤的地方",
                evidence="我讨厌拥挤的地方。",
            ),
        ],
    )
    with pytest.raises(ValueError, match="comparison"):
        parse_open_memory_retrieval_dataset(cross_cohort)


def test_abstain_requires_reason() -> None:
    no_reason = _dataset(
        [
            _case(
                "OPEN-02",
                cohort="unanswerable_unknown",
                query="这个人住在哪里",
                expected_keys=[],
                expected_predicate=None,
                answerability="abstain",
            )
        ],
        facts=[_fact("likes-coffee")],
    )
    with pytest.raises(ValueError, match="abstain_reason"):
        parse_open_memory_retrieval_dataset(no_reason)


def test_importance_targets_must_exist_and_be_explicit_salience() -> None:
    ghost_target = _dataset(
        [
            _case(
                "OPEN-01",
                cohort="explicit_salience",
                importance_targets=["ghost-fact"],
            )
        ]
    )
    with pytest.raises(ValueError, match="ghost-fact"):
        parse_open_memory_retrieval_dataset(ghost_target)

    plain_target = _dataset(
        [
            _case(
                "OPEN-01",
                cohort="explicit_salience",
                importance_targets=["likes-coffee"],
            )
        ]
    )
    with pytest.raises(ValueError, match="salience"):
        parse_open_memory_retrieval_dataset(plain_target)


def test_rejects_unknown_open_salience_basis() -> None:
    bad_facts = [
        _fact(
            "important-coffee",
            salience={"level": 1, "basis": "explicit_important"},
        )
    ]
    with pytest.raises(ValueError, match="salience"):
        parse_open_memory_retrieval_dataset(
            _dataset(
                [
                    _case(
                        "OPEN-01",
                        cohort="explicit_salience",
                        importance_targets=["important-coffee"],
                    )
                ],
                facts=bad_facts,
            )
        )
