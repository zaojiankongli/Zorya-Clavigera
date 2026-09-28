from __future__ import annotations

from sora.cognition.open_retrieval_eval import (
    evaluate_open_case,
    summarize_open_retrieval,
)
from sora.cognition.retrieval_eval import CandidateStageTrace
from sora.evaluation_data import OpenMemoryRetrievalCase


def _case(**overrides: object) -> OpenMemoryRetrievalCase:
    values: dict[str, object] = {
        "id": "OPEN-TEST-01",
        "query": "她喜欢什么",
        "cohort": "known_paraphrase",
        "expected_keys": ("likes-coffee",),
        "expected_predicate": "likes",
        "answerability": "answerable",
        "time_scope": "current",
        "importance_targets": (),
        "comparison_keys": (),
        "abstain_reason": None,
    }
    values.update(overrides)
    return OpenMemoryRetrievalCase(**values)  # type: ignore[arg-type]


def _candidate(
    key: str,
    *,
    eligible: bool = True,
    filter_reason: str | None = None,
    baseline: int = 1,
    reranked: int = 1,
    selected: int | None = 1,
    signal_rank: int = 1,
) -> CandidateStageTrace:
    return CandidateStageTrace(
        key=key,
        route_ranks={"user_predicate": baseline},
        eligible=eligible,
        filter_reason=(
            None
            if eligible
            else filter_reason or "subject_or_predicate_mismatch"
        ),
        baseline_rank=baseline,
        reranked_rank=reranked,
        selected_rank=selected,
        signal_ranks={"explicit_importance": signal_rank},
        salience_present=key.startswith("important"),
        salience_level=1 if key.startswith("important") else 0,
        salience_basis="explicit_importance" if key.startswith("important") else None,
        salience_status="active" if key.startswith("important") else None,
    )


def test_open_case_reports_stage_failure_without_raw_content() -> None:
    result = evaluate_open_case(
        _case(),
        candidates=(_candidate("wrong-fact", eligible=False, selected=None),),
        selected_keys=("wrong-fact",),
        fact_predicates={"wrong-fact": "likes"},
    )

    assert result.passed is False
    assert result.failed_stages == (
        "candidate_pool",
        "policy_filter",
        "final_selection",
    )
    assert all("她喜欢什么" not in str(check) for check in result.checks)
    assert "likes-coffee" not in str(result.checks)


def test_open_abstain_case_rejects_eligible_memory_fact() -> None:
    result = evaluate_open_case(
        _case(
            id="OPEN-UNKNOWN",
            cohort="unanswerable_unknown",
            query="她住在哪里",
            expected_keys=(),
            expected_predicate=None,
            answerability="abstain",
            abstain_reason="no evidence",
        ),
        candidates=(_candidate("near-miss"),),
        selected_keys=(),
        fact_predicates={"near-miss": "likes"},
    )

    assert result.passed is False
    assert "policy_filter" in result.failed_stages
    assert "abstain" not in result.failed_stages


def test_open_importance_pairwise_requires_eligible_target_and_control() -> None:
    result = evaluate_open_case(
        _case(
            id="OPEN-SAL",
            cohort="explicit_salience",
            expected_keys=("important-noise",),
            expected_predicate="sensitive_to",
            importance_targets=("important-noise",),
            comparison_keys=("ordinary-cold",),
        ),
        candidates=(
            _candidate("important-noise", baseline=2, reranked=1, signal_rank=1),
            _candidate("ordinary-cold", baseline=1, reranked=2, signal_rank=2),
        ),
        selected_keys=("important-noise",),
        fact_predicates={"important-noise": "sensitive_to"},
    )

    assert result.passed is True
    assert result.importance_requested_pairs == 1
    assert result.importance_candidate_pairs == 1
    assert result.importance_eligible_pairs == 1
    assert result.importance_business_hits == 1


def test_open_importance_pairwise_keeps_object_scoped_control_rankable() -> None:
    result = evaluate_open_case(
        _case(
            id="OPEN-SCOPED-SAL",
            cohort="explicit_salience",
            expected_keys=("important-crowds",),
            expected_predicate="dislikes",
            importance_targets=("important-crowds",),
            comparison_keys=("ordinary-spicy",),
        ),
        candidates=(
            _candidate("important-crowds", baseline=1, reranked=1),
            _candidate(
                "ordinary-spicy",
                eligible=False,
                filter_reason="object_not_exact",
                baseline=2,
                reranked=2,
                selected=None,
                signal_rank=2,
            ),
        ),
        selected_keys=("important-crowds",),
        fact_predicates={
            "important-crowds": "dislikes",
            "ordinary-spicy": "dislikes",
        },
    )

    assert result.passed is True
    assert result.importance_eligible_pairs == 1
    assert result.importance_business_hits == 1


def test_open_summary_projects_cohorts_and_acceptance() -> None:
    passing = evaluate_open_case(
        _case(),
        candidates=(_candidate("likes-coffee"),),
        selected_keys=("likes-coffee",),
        fact_predicates={"likes-coffee": "likes"},
    )
    abstain = evaluate_open_case(
        _case(
            id="OPEN-UNKNOWN",
            cohort="unanswerable_unknown",
            query="她住哪里",
            expected_keys=(),
            expected_predicate=None,
            answerability="abstain",
            abstain_reason="not recorded",
        ),
        candidates=(),
        selected_keys=(),
        fact_predicates={},
    )

    metrics = summarize_open_retrieval(
        (passing, abstain),
        dataset_id="sora-memory-retrieval-open-cn-v1",
        dataset_version=1,
        dataset_case_count=2,
    )

    assert metrics["metric_mode"] == "open_memory_retrieval_v1"
    assert metrics["cases"] == 2
    assert metrics["answerable_targets"] == 1
    assert metrics["final_recall_at_5"] == 1.0
    assert metrics["false_answer_rate"] == 0.0
    assert metrics["by_cohort"]["known_paraphrase"]["cases"] == 1
    assert metrics["accepted"] is True
    assert metrics["failure_samples"] == []
