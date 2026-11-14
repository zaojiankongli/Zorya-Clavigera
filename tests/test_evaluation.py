from __future__ import annotations

import base64
import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from urllib.error import URLError
from urllib.parse import quote

import pytest

from sora.cognition.retrieval_eval import (
    CandidateStageTrace,
    ImportanceProbeTrace,
    RetrievalCaseTrace,
    StageOrderExpectation,
    summarize_retrieval_stages,
)
from sora.cognition.salience_eval import (
    SalienceContractCase,
    parse_salience_contract,
    summarize_salience_contract,
)
from sora.evaluation import (
    CORE_ROOT,
    EVALUATIONS,
    REPO_ROOT,
    EvaluationSpec,
    _command_for,
    _parse_embedding_metrics_json,
    _parse_open_embedding_metrics_json,
    _parse_open_retrieval_lines,
    _parse_open_retrieval_metrics_json,
    _parse_quality_metrics_json,
    _run_one,
    run_evaluations,
)
from sora.evaluation_data import (
    load_embedding_retrieval_dataset,
    load_memory_retrieval_dataset,
    parse_embedding_retrieval_dataset,
    parse_memory_retrieval_dataset,
)
from sora.subproc import run_bounded

# Synthetic provider credentials. Every networked call in this file is mocked or aims
# at a `.invalid` base URL, so these never authenticate anything; they are assembled
# at runtime so no credential-shaped literal ships in source. The redaction test
# needs one exact known value to assert it is scrubbed from subprocess output.
FAKE_PROVIDER_KEY = "-".join(["test", "key"])
CONFIGURED_PROVIDER_KEY = "-".join(["configured", "key"])
REDACTION_PROBE_SECRET = "-".join(["secret", "value"])


def test_retrieval_stage_metrics_separate_candidate_policy_and_ranker() -> None:
    coffee = CandidateStageTrace(
        key="likes-coffee",
        route_ranks={"fts_literal": 1},
        eligible=True,
        filter_reason=None,
        baseline_rank=2,
        reranked_rank=1,
        selected_rank=1,
        signal_ranks={"explicit_importance": 1},
    )
    tea = CandidateStageTrace(
        key="likes-tea",
        route_ranks={"fts_literal": 2},
        eligible=True,
        filter_reason=None,
        baseline_rank=1,
        reranked_rank=2,
        selected_rank=None,
        signal_ranks={"explicit_importance": 2},
    )
    near_miss = CandidateStageTrace(
        key="location-current",
        route_ranks={"fts_literal": 1},
        eligible=False,
        filter_reason="object_not_exact",
        baseline_rank=1,
        reranked_rank=1,
        selected_rank=None,
    )
    cases = (
        RetrievalCaseTrace(
            case_id="RET-POSITIVE",
            answer_limit=5,
            evaluation_layers=frozenset(
                {"candidate_pool", "fts_route", "policy_filter", "ranker", "final_selection"}
            ),
            expected_keys=frozenset({"likes-coffee"}),
            selected_keys=("likes-coffee",),
            candidates=(coffee, tea),
        ),
        RetrievalCaseTrace(
            case_id="RET-ABSTAIN",
            answer_limit=5,
            evaluation_layers=frozenset(
                {"candidate_pool", "fts_route", "policy_filter", "final_selection", "abstain"}
            ),
            expected_keys=frozenset(),
            selected_keys=(),
            candidates=(near_miss,),
        ),
    )
    probes = (
        ImportanceProbeTrace(
            probe_id="IMP-TEST",
            limit=1,
            important_keys=frozenset({"likes-coffee"}),
            selected_keys=("likes-coffee",),
            candidates=(coffee, tea),
        ),
    )

    metrics = summarize_retrieval_stages(cases, probes)

    assert metrics["candidate_pool"]["relevant_recall"] == 1.0
    assert metrics["fts_route"]["relevant_recall"] == 1.0
    assert metrics["final_selection"]["relevant_recall"] == 1.0
    assert metrics["policy_filter"]["negative_eligible_rate"] == 0.0
    assert metrics["ranker"]["baseline_hit_at_1"] == 0.0
    assert metrics["ranker"]["reranked_hit_at_1"] == 1.0
    assert metrics["ranker"]["baseline_mrr"] == 0.5
    assert metrics["ranker"]["reranked_mrr"] == 1.0
    assert metrics["importance"]["baseline_recall_at_limit"] == 0.0
    assert metrics["importance"]["reranked_recall_at_limit"] == 1.0
    assert metrics["importance"]["business_recall_at_limit"] == 1.0
    assert metrics["importance"]["rerank_gain_at_limit"] == 1.0
    assert metrics["error_examples"] == []
    assert metrics["near_misses"][0]["filter_reason"] == "object_not_exact"


def test_retrieval_stage_order_expectations_are_checked_per_registered_stage() -> None:
    middle = CandidateStageTrace(
        key="name-middle",
        route_ranks={"user_predicate": 2},
        eligible=True,
        filter_reason=None,
        baseline_rank=2,
        reranked_rank=1,
        selected_rank=None,
        signal_ranks={"explicit_importance": 1},
        salience_present=True,
        salience_level=1,
        salience_basis="explicit_importance",
        salience_status="active",
    )
    earliest = CandidateStageTrace(
        key="name-earliest",
        route_ranks={"user_predicate": 1},
        eligible=True,
        filter_reason=None,
        baseline_rank=1,
        reranked_rank=2,
        selected_rank=1,
        signal_ranks={"explicit_importance": 2},
    )
    expectation = StageOrderExpectation(
        stage="signal:explicit_importance",
        before_key="name-middle",
        after_key="name-earliest",
    )
    case = RetrievalCaseTrace(
        case_id="RET-EVENT-TIME-RANKING",
        answer_limit=5,
        evaluation_layers=frozenset(
            {"candidate_pool", "policy_filter", "ranker", "final_selection"}
        ),
        expected_keys=frozenset({"name-earliest"}),
        selected_keys=("name-earliest",),
        candidates=(middle, earliest),
        stage_order_expectations=(expectation,),
    )

    metrics = summarize_retrieval_stages((case,), ())

    diagnostic = metrics["case_diagnostics"][0]
    assert diagnostic["stage_order_expectations"] == [
        {
            "stage": "signal:explicit_importance",
            "before_key": "name-middle",
            "after_key": "name-earliest",
            "before_rank": 1,
            "after_rank": 2,
            "passed": True,
        }
    ]
    assert diagnostic["selected"] == ["name-earliest"]
    assert metrics["error_examples"] == []

    reversed_case = RetrievalCaseTrace(
        case_id="RET-EVENT-TIME-RANKING-FAIL",
        answer_limit=5,
        evaluation_layers=case.evaluation_layers,
        expected_keys=case.expected_keys,
        selected_keys=case.selected_keys,
        candidates=case.candidates,
        stage_order_expectations=(
            StageOrderExpectation(
                stage="signal:explicit_importance",
                before_key="name-earliest",
                after_key="name-middle",
            ),
        ),
    )
    failed_metrics = summarize_retrieval_stages((reversed_case,), ())
    assert failed_metrics["error_examples"][0]["stage"] == (
        "stage_order:signal:explicit_importance"
    )


def test_retrieval_stage_metrics_reports_pairwise_priority_after_policy_filter() -> None:
    target = CandidateStageTrace(
        key="likes-coffee",
        route_ranks={"user_predicate": 1},
        eligible=True,
        filter_reason=None,
        baseline_rank=2,
        reranked_rank=1,
        selected_rank=1,
        signal_ranks={"explicit_importance": 1},
        salience_present=True,
        salience_level=1,
        salience_basis="explicit_importance",
        salience_status="active",
    )
    routine = CandidateStageTrace(
        key="likes-tea",
        route_ranks={"user_predicate": 2},
        eligible=True,
        filter_reason=None,
        baseline_rank=1,
        reranked_rank=2,
        selected_rank=2,
        signal_ranks={"explicit_importance": 2},
        salience_present=True,
        salience_level=0,
        salience_basis="explicit_deemphasis",
        salience_status="active",
    )
    filtered = CandidateStageTrace(
        key="filtered-decoy",
        route_ranks={"fts_literal": 1},
        eligible=False,
        filter_reason="object_not_exact",
        baseline_rank=3,
        reranked_rank=3,
        selected_rank=None,
    )
    metrics = summarize_retrieval_stages(
        (),
        (
            ImportanceProbeTrace(
                probe_id="IMP-PAIRWISE",
                limit=1,
                important_keys=frozenset({"likes-coffee"}),
                selected_keys=("likes-coffee",),
                candidates=(target, routine, filtered),
                comparison_keys=frozenset({"likes-tea", "filtered-decoy"}),
            ),
        ),
    )

    precedence = metrics["importance"]["pairwise_precedence"]
    assert precedence["requested_pairs"] == 2
    assert precedence["candidate_pairs"] == 2
    assert precedence["eligible_pairs"] == 1
    assert precedence["signal_ranked_pairs"] == 1
    assert precedence["coverage_status"] == "measured"
    assert precedence["baseline_hits"] == 0
    assert precedence["signal_hits"] == 1
    assert precedence["business_hits"] == 1
    assert precedence["baseline_accuracy"] == 0.0
    assert precedence["signal_accuracy"] == 1.0
    assert precedence["business_accuracy"] == 1.0
    diagnostic = metrics["importance_probe_diagnostics"][0]
    assert diagnostic["candidate_salience"]["likes-coffee"] == {
        "present": True,
        "level": 1,
        "basis": "explicit_importance",
        "status": "active",
    }
    assert diagnostic["candidate_salience"]["likes-tea"] == {
        "present": True,
        "level": 0,
        "basis": "explicit_deemphasis",
        "status": "active",
    }
    assert diagnostic["candidate_salience"]["filtered-decoy"] == {
        "present": False,
        "level": 0,
        "basis": None,
        "status": None,
    }


def test_pairwise_signal_accuracy_is_unavailable_when_any_eligible_trace_is_missing() -> None:
    target = CandidateStageTrace(
        key="important",
        route_ranks={"user_predicate": 1},
        eligible=True,
        filter_reason=None,
        baseline_rank=1,
        reranked_rank=1,
        selected_rank=1,
        signal_ranks={"explicit_importance": 1},
    )
    unscored_comparison = CandidateStageTrace(
        key="comparison",
        route_ranks={"user_predicate": 2},
        eligible=True,
        filter_reason=None,
        baseline_rank=2,
        reranked_rank=2,
        selected_rank=None,
    )
    metrics = summarize_retrieval_stages(
        (),
        (
            ImportanceProbeTrace(
                probe_id="IMP-PARTIAL-SIGNAL",
                limit=1,
                important_keys=frozenset({"important"}),
                selected_keys=("important",),
                candidates=(target, unscored_comparison),
                comparison_keys=frozenset({"comparison"}),
            ),
        ),
    )

    precedence = metrics["importance"]["pairwise_precedence"]
    assert precedence["eligible_pairs"] == 1
    assert precedence["signal_ranked_pairs"] == 0
    assert precedence["coverage_status"] == "signal_incomplete"
    assert precedence["signal_accuracy"] is None
    assert precedence["signal_pair_coverage"] == 0.0
    missing_signal = next(
        error
        for error in metrics["error_examples"]
        if error["stage"] == "importance_signal_missing"
    )
    assert missing_signal["keys"] == ["comparison"]


def test_importance_metrics_are_grouped_by_registered_signal() -> None:
    alpha_target = CandidateStageTrace(
        key="alpha-target",
        route_ranks={"user_predicate": 1},
        eligible=True,
        filter_reason=None,
        baseline_rank=2,
        reranked_rank=1,
        selected_rank=1,
        signal_ranks={"alpha": 1},
    )
    alpha_comparison = CandidateStageTrace(
        key="alpha-comparison",
        route_ranks={"user_predicate": 2},
        eligible=True,
        filter_reason=None,
        baseline_rank=1,
        reranked_rank=2,
        selected_rank=2,
        signal_ranks={"alpha": 2},
    )
    beta_target = CandidateStageTrace(
        key="beta-target",
        route_ranks={"user_predicate": 1},
        eligible=True,
        filter_reason=None,
        baseline_rank=1,
        reranked_rank=1,
        selected_rank=1,
        signal_ranks={"beta": 1},
    )
    beta_comparison = CandidateStageTrace(
        key="beta-comparison",
        route_ranks={"user_predicate": 2},
        eligible=True,
        filter_reason=None,
        baseline_rank=2,
        reranked_rank=2,
        selected_rank=2,
        signal_ranks={"beta": 2},
    )
    metrics = summarize_retrieval_stages(
        (),
        (
            ImportanceProbeTrace(
                probe_id="IMP-ALPHA",
                limit=1,
                important_keys=frozenset({"alpha-target"}),
                selected_keys=("alpha-target",),
                candidates=(alpha_target, alpha_comparison),
                signal_name="alpha",
                comparison_keys=frozenset({"alpha-comparison"}),
                cohort="likes",
            ),
            ImportanceProbeTrace(
                probe_id="IMP-BETA",
                limit=1,
                important_keys=frozenset({"beta-target"}),
                selected_keys=("beta-target",),
                candidates=(beta_target, beta_comparison),
                signal_name="beta",
                comparison_keys=frozenset({"beta-comparison"}),
                cohort="sensitive_to",
            ),
        ),
    )

    importance = metrics["importance"]
    assert importance["signal_name"] == "mixed"
    assert set(importance["by_signal"]) == {"alpha", "beta"}
    assert importance["by_signal"]["alpha"]["signal_name"] == "alpha"
    assert importance["by_signal"]["beta"]["signal_name"] == "beta"
    assert importance["by_signal"]["alpha"]["pairwise_precedence"]["signal_accuracy"] == 1.0
    assert importance["by_signal"]["beta"]["pairwise_precedence"]["signal_accuracy"] == 1.0
    assert set(importance["by_cohort"]) == {"likes", "sensitive_to"}
    assert importance["by_cohort"]["likes"]["pairwise_precedence"]["eligible_pairs"] == 1
    assert (
        importance["by_cohort"]["sensitive_to"]["pairwise_precedence"]["signal_accuracy"]
        == 1.0
    )


def test_salience_contract_summary_keeps_compact_failure_details() -> None:
    summary = summarize_salience_contract(
        (
            SalienceContractCase(
                case_id="SAL-PASS",
                passed=True,
                expected="1:explicit_importance",
                actual="1:explicit_importance",
            ),
            SalienceContractCase(
                case_id="SAL-FAIL",
                passed=False,
                expected="none",
                actual="1:explicit_importance",
                detail="unexpected promotion",
            ),
        )
    )

    assert summary == {
        "cases": 2,
        "passed": 1,
        "failed": 1,
        "accuracy": 0.5,
        "case_ids": ["SAL-PASS", "SAL-FAIL"],
        "failed_case_ids": ["SAL-FAIL"],
        "by_category": {
            "general": {
                "cases": 2,
                "passed": 1,
                "failed": 1,
                "accuracy": 0.5,
            }
        },
        "errors": [
            {
                "case_id": "SAL-FAIL",
                "expected": "none",
                "actual": "1:explicit_importance",
                "detail": "unexpected promotion",
            }
        ],
    }


def test_salience_contract_parser_preserves_versioned_extensibility() -> None:
    spec = parse_salience_contract(
        {
            "version": 1,
            "extraction_cases": [
                {
                    "id": "SAL-EXTRACT",
                    "text": "我很重视茶。",
                    "expected": "1:explicit_importance",
                    "category": "extraction",
                }
            ],
            "scenarios": [
                {
                    "id": "SAL-SCENARIO",
                    "category": "revision",
                    "steps": [
                        {
                            "op": "evidence",
                            "alias": "e1",
                            "content": "记录喜欢茶",
                            "source": "fixture",
                            "future_metadata": {"source_revision": 2},
                        },
                        {
                            "op": "upsert",
                            "alias": "x",
                            "evidence_ref": "e1",
                            "subject": "user",
                            "predicate": "likes",
                            "object": "茶",
                        },
                    ],
                    "checks": [
                        {
                            "id": "SAL-CHECK",
                            "type": "operation",
                            "result_ref": "x",
                            "expected": "accepted",
                            "future_metadata": "preserved",
                        }
                    ],
                }
            ],
        }
    )

    assert spec.version == 1
    assert spec.extraction_cases[0].case_id == "SAL-EXTRACT"
    assert spec.scenarios[0].steps[0]["future_metadata"] == {"source_revision": 2}
    assert spec.scenarios[0].checks[0]["type"] == "operation"
    assert spec.scenarios[0].checks[0]["future_metadata"] == "preserved"


def test_salience_contract_v3_parses_assertion_binding_expectations() -> None:
    spec = parse_salience_contract(
        {
            "version": 3,
            "extraction_cases": [
                {
                    "id": "SAL-BINDING",
                    "text": "我很重视工作，我喜欢咖啡。",
                    "expected": "1:explicit_importance",
                    "category": "binding",
                    "expected_assertions": [
                        {
                            "subject": "user",
                            "predicate": "likes",
                            "object": "咖啡",
                            "importance": "none",
                        }
                    ],
                }
            ],
            "scenarios": [
                {
                    "id": "SAL-SCENARIO",
                    "category": "revision",
                    "steps": [
                        {
                            "op": "evidence",
                            "alias": "e1",
                            "content": "记录喜欢茶",
                            "source": "fixture",
                        },
                        {
                            "op": "upsert",
                            "alias": "x",
                            "evidence_ref": "e1",
                            "subject": "user",
                            "predicate": "likes",
                            "object": "茶",
                        },
                    ],
                    "checks": [
                        {
                            "id": "SAL-CHECK",
                            "type": "operation",
                            "result_ref": "x",
                            "expected": "accepted",
                        }
                    ],
                }
            ],
        }
    )

    assert spec.version == 3
    assert spec.extraction_cases[0].expected_assertions is not None
    assert spec.extraction_cases[0].expected_assertions[0].importance == "none"


def test_salience_contract_v2_rejects_assertion_binding_expectations() -> None:
    with pytest.raises(ValueError, match="requires salience contract version 3"):
        parse_salience_contract(
            {
                "version": 2,
                "extraction_cases": [
                    {
                        "id": "SAL-BINDING",
                        "text": "我喜欢咖啡。",
                        "expected": "none",
                        "category": "binding",
                        "expected_assertions": [],
                    }
                ],
                "scenarios": [],
            }
        )


def test_salience_contract_parser_rejects_duplicate_check_ids() -> None:
    with pytest.raises(ValueError, match="duplicate salience contract case id"):
        parse_salience_contract(
            {
                "version": 1,
                "extraction_cases": [
                    {
                        "id": "DUPLICATE",
                        "text": "我喜欢茶。",
                        "expected": "none",
                        "category": "extraction",
                    }
                ],
                "scenarios": [
                    {
                        "id": "SAL-SCENARIO",
                        "category": "revision",
                        "steps": [
                            {
                                "op": "evidence",
                                "alias": "e1",
                                "content": "fixture",
                                "source": "fixture",
                            },
                            {
                                "op": "upsert",
                                "alias": "assertion",
                                "evidence_ref": "e1",
                                "subject": "user",
                                "predicate": "likes",
                                "object": "tea",
                            },
                        ],
                        "checks": [
                            {
                                "id": "DUPLICATE",
                                "type": "operation",
                                "result_ref": "assertion",
                                "expected": "accepted",
                            }
                        ],
                    }
                ],
            }
        )


def test_retrieval_stage_metrics_reports_candidate_generation_failure() -> None:
    case = RetrievalCaseTrace(
        case_id="RET-MISSING",
        answer_limit=5,
        evaluation_layers=frozenset(
            {"candidate_pool", "policy_filter", "ranker", "final_selection"}
        ),
        expected_keys=frozenset({"name-current"}),
        selected_keys=(),
        candidates=(),
    )

    metrics = summarize_retrieval_stages((case,), ())

    assert metrics["error_examples"] == [
        {
            "case_id": "RET-MISSING",
            "stage": "candidate_pool",
            "keys": ["name-current"],
            "candidate_details": [],
        }
    ]


def test_retrieval_stage_metrics_separates_ranker_from_final_selection_policy() -> None:
    case = RetrievalCaseTrace(
        case_id="RET-TEMPORAL-POLICY",
        answer_limit=5,
        evaluation_layers=frozenset(
            {"candidate_pool", "policy_filter", "ranker", "final_selection"}
        ),
        expected_keys=frozenset({"name-old"}),
        selected_keys=(),
        candidates=(
            CandidateStageTrace(
                key="name-old",
                route_ranks={"user_predicate": 1},
                eligible=True,
                filter_reason=None,
                baseline_rank=1,
                reranked_rank=1,
                selected_rank=None,
            ),
        ),
    )

    metrics = summarize_retrieval_stages((case,), ())

    assert [error["stage"] for error in metrics["error_examples"]] == ["final_selection"]


def test_catalog_ids_are_unique_and_point_to_checked_in_scripts() -> None:
    ids = [spec.id for spec in EVALUATIONS]
    assert len(ids) == len(set(ids))
    for spec in EVALUATIONS:
        if spec.script is not None or spec.script_path is not None:
            assert spec.output_parser
            if spec.script_path is not None:
                assert (REPO_ROOT / spec.script_path).is_file()
            else:
                assert (CORE_ROOT / "scripts" / spec.script).is_file()
        else:
            assert spec.test_files
            assert spec.output_parser is None
            assert all((CORE_ROOT / item).resolve().is_file() for item in spec.test_files)


def test_embedding_dataset_is_versioned_and_drives_provider_case_inventory() -> None:
    dataset_path = REPO_ROOT / "evals" / "embedding_retrieval_cn_v1.json"
    dataset = load_embedding_retrieval_dataset(dataset_path)

    assert dataset.dataset_id == "sora-embedding-retrieval-cn-v1"
    assert dataset.version == 3
    assert dataset.case_count == 32
    assert len(dataset.facts) == 5
    assert len(dataset.library_facts) == 8
    assert len(dataset.fts_cases) == len(dataset.vector_cases) == 6
    assert len(dataset.rewrite_cases) == 10
    assert len(dataset.open_rewrite_cases) == 7
    assert len(dataset.library_raw_cases) == 3
    assert dataset.vector_expect["最早怎么称呼"] == "old-name"
    assert dataset.open_rewrite_cases[1].id == "OPEN-02"
    assert dataset.open_rewrite_cases[1].query == "她户口本上写啥"
    assert dataset.open_rewrite_cases[1].expected == "abstain"
    rewrite_expectations = {case.id: case.expected for case in dataset.rewrite_cases}
    assert rewrite_expectations == {
        "REWRITE-01": "new-name",
        "REWRITE-02": "abstain",
        "REWRITE-03": "coffee",
        "REWRITE-04": "old-name",
        "REWRITE-05": "abstain",
        "REWRITE-06": "job",
        "REWRITE-07": "dislike-tea",
        "REWRITE-08": "dislike-tea",
        "REWRITE-09": "pet",
        "REWRITE-10": "season",
    }


def test_memory_dataset_contract_loads_versioned_facts_cases_and_salience() -> None:
    dataset = load_memory_retrieval_dataset(
        REPO_ROOT / "evals" / "memory_retrieval_cn_v1.json"
    )

    assert dataset.dataset_id == "sora-memory-retrieval-cn-v1"
    assert dataset.version == 11
    assert len(dataset.facts) == 17
    assert len(dataset.cases) == 15
    assert len(dataset.importance_probes) == 5
    assert dataset.answer_limit == 5
    assert dataset.importance_limit == 3
    assert dataset.salience_contract.version == 3
    assert len(dataset.salience_contract.extraction_cases) == 11
    binding_case = next(
        case
        for case in dataset.salience_contract.extraction_cases
        if case.case_id == "SAL-BINDING-OTHER-TARGET-BEFORE"
    )
    assert binding_case.expected_assertions is not None
    assert binding_case.expected_assertions[0].importance == "none"
    assert dataset.cases[1].expected_keys == ("name-old",)
    assert dataset.facts[0].key == "name-current"
    assert dataset.facts[0].occurred_at == "2026-01-03T00:00:00+00:00"
    assert dataset.facts[2].key == "name-middle"
    assert dataset.facts[2].occurred_at == "2026-01-02T00:00:00+00:00"
    assert dataset.cases[1].stage_order_expectations == (
        StageOrderExpectation(
            stage="signal:explicit_importance",
            before_key="name-middle",
            after_key="name-old",
        ),
    )
    assert dataset.cases[-2].id == "RET-14"
    assert dataset.cases[-2].expected_keys == (
        "dislikes-cilantro",
        "dislikes-spicy",
    )
    assert dataset.cases[-1].id == "RET-15"
    assert dataset.cases[-1].expected_keys == (
        "has_pet-goldfish",
        "has_pet-cat",
    )
    pet_facts = {fact.key: fact for fact in dataset.facts if fact.predicate == "has_pet"}
    assert set(pet_facts) == {"has_pet-goldfish", "has_pet-cat"}
    assert pet_facts["has_pet-goldfish"].importance_tier == "high"
    assert pet_facts["has_pet-cat"].importance_tier == "routine"
    assert dataset.importance_probes[0].comparison_keys == (
        "likes-tea",
        "likes-books",
        "likes-hiking",
    )
    assert dataset.importance_probes[0].comparison_basis
    assert dataset.importance_probes[1].query == "我对什么敏感"
    assert dataset.importance_probes[1].comparison_keys == ("boundary-light",)
    assert "level-0" in dataset.importance_probes[1].comparison_basis
    assert dataset.importance_probes[2].query == "不喜欢的东西是什么"
    assert dataset.importance_probes[2].important_keys == ("dislikes-spicy",)
    assert dataset.importance_probes[2].comparison_keys == ("dislikes-cilantro",)
    assert "level-0" in dataset.importance_probes[2].comparison_basis
    assert dataset.importance_probes[3].query == "养了什么"
    assert dataset.importance_probes[3].important_keys == ("has_pet-goldfish",)
    assert dataset.importance_probes[3].comparison_keys == ("has_pet-cat",)
    assert dataset.importance_probes[3].comparison_basis
    assert len(dataset.salience_contract.extraction_cases) == 11
    assert len(dataset.salience_contract.scenarios) == 12
    assert len(dataset.salience_contract.scale_cases) == 1
    scale = dataset.salience_contract.scale_cases[0]
    assert scale.case_id == "SAL-SCALE-MIXED-5000"
    assert sum(profile.count for profile in scale.profiles) == 5000
    assert scale.expectation.assertion_count == 5001


def test_memory_dataset_rejects_invalid_event_times_and_rank_expectations() -> None:
    raw = json.loads(
        (REPO_ROOT / "evals" / "memory_retrieval_cn_v1.json").read_text(
            encoding="utf-8"
        )
    )
    naive_event_time = copy.deepcopy(raw)
    naive_event_time["facts"][0]["occurred_at"] = "2026-01-03T00:00:00"
    with pytest.raises(ValueError, match="ISO 8601 timestamp with timezone"):
        parse_memory_retrieval_dataset(naive_event_time)

    unknown_stage = copy.deepcopy(raw)
    unknown_stage["cases"][1]["stage_order_expectations"][0]["stage"] = "sql:raw"
    with pytest.raises(ValueError, match="unsupported stage order expectation"):
        parse_memory_retrieval_dataset(unknown_stage)

    unknown_candidate = copy.deepcopy(raw)
    unknown_candidate["cases"][1]["stage_order_expectations"][0][
        "after_key"
    ] = "missing-fact"
    with pytest.raises(ValueError, match="unknown fact key"):
        parse_memory_retrieval_dataset(unknown_candidate)


def test_memory_dataset_contract_rejects_dangling_case_and_probe_references() -> None:
    raw = json.loads(
        (REPO_ROOT / "evals" / "memory_retrieval_cn_v1.json").read_text(
            encoding="utf-8"
        )
    )
    dangling_case = copy.deepcopy(raw)
    dangling_case["cases"][0]["expected_keys"] = ["missing-fact"]
    with pytest.raises(ValueError, match="unknown fact key"):
        parse_memory_retrieval_dataset(dangling_case)

    dangling_probe = copy.deepcopy(raw)
    dangling_probe["importance_probes"][0]["important_keys"] = ["missing-fact"]
    with pytest.raises(ValueError, match="unknown fact key"):
        parse_memory_retrieval_dataset(dangling_probe)

    dangling_comparison = copy.deepcopy(raw)
    dangling_comparison["importance_probes"][0]["comparison_keys"] = ["missing-fact"]
    with pytest.raises(ValueError, match="unknown fact key"):
        parse_memory_retrieval_dataset(dangling_comparison)

    overlapping_comparison = copy.deepcopy(raw)
    overlapping_comparison["importance_probes"][0]["comparison_keys"] = ["likes-coffee"]
    with pytest.raises(ValueError, match="cannot also be an importance target"):
        parse_memory_retrieval_dataset(overlapping_comparison)


def test_memory_dataset_contract_rejects_unknown_salience_operations_before_execution() -> None:
    raw = json.loads(
        (REPO_ROOT / "evals" / "memory_retrieval_cn_v1.json").read_text(
            encoding="utf-8"
        )
    )
    raw["salience_contract"]["scenarios"][0]["steps"][0]["op"] = "run_python"

    with pytest.raises(ValueError, match="unsupported salience step operation"):
        parse_memory_retrieval_dataset(raw)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda raw: raw["facts"][0].update(confidence=float("nan")), "confidence"),
        (lambda raw: raw["facts"][0].update(confidence=10**10000), "confidence"),
        (
            lambda raw: raw["cases"][0].update(evaluation_layers=["candidate_pool", "typo"]),
            "unknown layer",
        ),
        (
            lambda raw: raw["importance_probes"][0].update(limit=2),
            "must match metrics.importance_limit",
        ),
        (
            lambda raw: raw["salience_contract"]["scenarios"][0]["checks"][0].update(
                type="unregistered_check"
            ),
            "unsupported salience check type",
        ),
        (
            lambda raw: raw["salience_contract"]["scale_cases"][0].update(
                route="fts_literal"
            ),
            "unsupported salience scale route",
        ),
    ],
)
def test_memory_dataset_contract_rejects_invalid_schema_before_evaluation(
    mutate, message: str
) -> None:
    raw = json.loads(
        (REPO_ROOT / "evals" / "memory_retrieval_cn_v1.json").read_text(
            encoding="utf-8"
        )
    )
    mutate(raw)

    with pytest.raises(ValueError, match=message):
        parse_memory_retrieval_dataset(raw)


def test_salience_contract_rejects_empty_sections_and_non_integer_version() -> None:
    raw = json.loads(
        (REPO_ROOT / "evals" / "memory_retrieval_cn_v1.json").read_text(
            encoding="utf-8"
        )
    )["salience_contract"]
    empty = copy.deepcopy(raw)
    empty["scenarios"] = []
    with pytest.raises(ValueError, match="scenarios must be a non-empty array"):
        parse_salience_contract(empty)

    boolean_version = copy.deepcopy(raw)
    boolean_version["version"] = True
    with pytest.raises(ValueError, match="version must be an integer"):
        parse_salience_contract(boolean_version)


def test_salience_contract_v1_rejects_event_time_and_scale_v2_features() -> None:
    raw = json.loads(
        (REPO_ROOT / "evals" / "memory_retrieval_cn_v1.json").read_text(
            encoding="utf-8"
        )
    )["salience_contract"]
    for extraction_case in raw["extraction_cases"]:
        extraction_case.pop("expected_assertions", None)
    raw["version"] = 1

    with pytest.raises(ValueError, match="requires salience contract version 2"):
        parse_salience_contract(raw)


def test_embedding_dataset_rejects_duplicate_queries_and_unknown_labels() -> None:
    raw = json.loads(
        (REPO_ROOT / "evals" / "embedding_retrieval_cn_v1.json").read_text(
            encoding="utf-8"
        )
    )
    for stale_version in (1, 2):
        stale_labels = copy.deepcopy(raw)
        stale_labels["version"] = stale_version
        with pytest.raises(ValueError, match="unsupported embedding retrieval dataset"):
            parse_embedding_retrieval_dataset(stale_labels)

    duplicate = copy.deepcopy(raw)
    duplicated_case = copy.deepcopy(duplicate["vector_cases"][0])
    duplicated_case["id"] = "VECTOR-DUPLICATE"
    duplicate["vector_cases"].append(duplicated_case)
    with pytest.raises(ValueError, match="duplicate query"):
        parse_embedding_retrieval_dataset(duplicate)

    unknown_label = copy.deepcopy(raw)
    unknown_label["vector_cases"][0]["expected"] = "not-a-fact"
    with pytest.raises(ValueError, match="unknown vector fact id"):
        parse_embedding_retrieval_dataset(unknown_label)

    extra_fact_as_vector_target = copy.deepcopy(raw)
    extra_fact_as_vector_target["vector_cases"][0]["expected"] = "job"
    with pytest.raises(ValueError, match="unknown vector fact id"):
        parse_embedding_retrieval_dataset(extra_fact_as_vector_target)

    mismatched_queries = copy.deepcopy(raw)
    mismatched_queries["vector_cases"].pop()
    with pytest.raises(ValueError, match="exactly the fts_cases queries"):
        parse_embedding_retrieval_dataset(mismatched_queries)


def test_embedding_provider_metrics_parser_requires_typed_safe_telemetry() -> None:
    quality_groups = {
        name: {
            "cases": 1,
            "case_ids": [f"{name}-01"],
            "passed": 1,
            "failed": 0,
            "accuracy": 1.0,
            "failed_case_ids": [],
        }
        for name in (
            "fts",
            "fused",
            "vector_raw",
            "vector_policy",
            "rewrite",
            "open_rewrite",
            "library_raw",
        )
    }
    quality_groups["open_rewrite"] = {
        "cases": 7,
        "case_ids": [f"OPEN-{index:02d}" for index in range(1, 8)],
        "passed": 6,
        "failed": 1,
        "accuracy": 0.8571,
        "failed_case_ids": ["OPEN-03"],
    }
    valid = {
        "dataset_id": "sora-embedding-retrieval-cn-v1",
        "dataset_version": 3,
        "dataset_case_count": 32,
        "provider_profile": "siliconflow",
        "embedding_model": "BAAI/bge-m3",
        "rerank_model": "BAAI/bge-reranker-v2-m3",
        "requests_total": 5,
        "failed_requests": 0,
        "embedding_requests": 1,
        "rerank_requests": 4,
        "embedding_inputs": 67,
        "rerank_documents": 4,
        "embedding_dim": [1024],
        "latency_ms": {
            "embedding": {"count": 1, "p50_ms": 3.0, "p95_ms": 3.0, "max_ms": 3.0},
            "rerank": {"count": 4, "p50_ms": 2.0, "p95_ms": 4.0, "max_ms": 4.0},
        },
        "quality_cases": quality_groups,
    }
    output = "EMBED_METRICS " + json.dumps(valid)
    assert _parse_embedding_metrics_json(output) == valid
    assert _parse_embedding_metrics_json("EMBED_METRICS {malformed}") is None

    custom_dataset = copy.deepcopy(valid)
    custom_dataset["dataset_id"] = "custom-provider-dataset"
    custom_dataset["dataset_version"] = 2
    custom_dataset["dataset_case_count"] = 3
    assert _parse_embedding_metrics_json(
        "EMBED_METRICS " + json.dumps(custom_dataset)
    ) == custom_dataset

    invalid = {**valid, "requests_total": "5"}
    assert _parse_embedding_metrics_json("EMBED_METRICS " + json.dumps(invalid)) is None
    invalid_totals = {**valid, "requests_total": 4}
    assert _parse_embedding_metrics_json("EMBED_METRICS " + json.dumps(invalid_totals)) is None
    invalid_failed_requests = {**valid, "failed_requests": 6}
    assert (
        _parse_embedding_metrics_json("EMBED_METRICS " + json.dumps(invalid_failed_requests))
        is None
    )
    invalid_latency = copy.deepcopy(valid)
    invalid_latency["latency_ms"]["embedding"]["p95_ms"] = float("nan")
    assert _parse_embedding_metrics_json("EMBED_METRICS " + json.dumps(invalid_latency)) is None
    invalid_case_ids = copy.deepcopy(valid)
    invalid_case_ids["quality_cases"]["open_rewrite"]["failed_case_ids"] = [
        "OPEN-03",
        "OPEN-03",
    ]
    invalid_case_ids["quality_cases"]["open_rewrite"]["failed"] = 2
    assert _parse_embedding_metrics_json(
        "EMBED_METRICS " + json.dumps(invalid_case_ids)
    ) is None
    unknown_case_id = copy.deepcopy(valid)
    unknown_case_id["quality_cases"]["open_rewrite"]["failed_case_ids"] = ["OPEN-99"]
    assert _parse_embedding_metrics_json(
        "EMBED_METRICS " + json.dumps(unknown_case_id)
    ) is None


def test_embedding_provider_parser_validates_abstention_quality_and_cohorts() -> None:
    quality_groups = {
        name: {
            "cases": 1,
            "case_ids": [f"{name}-01"],
            "passed": 1,
            "failed": 0,
            "accuracy": 1.0,
            "failed_case_ids": [],
        }
        for name in (
            "fts",
            "fused",
            "vector_raw",
            "vector_policy",
            "rewrite",
            "open_rewrite",
            "library_raw",
        )
    }
    base = {
        "dataset_id": "sora-embedding-retrieval-cn-v1",
        "dataset_version": 3,
        "dataset_case_count": 32,
        "provider_profile": "mock",
        "embedding_model": "mock-model",
        "requests_total": 1,
        "failed_requests": 0,
        "embedding_requests": 1,
        "rerank_requests": 0,
        "embedding_inputs": 67,
        "rerank_documents": 0,
        "embedding_dim": [3],
        "latency_ms": {
            "embedding": {"count": 1, "p50_ms": 1.0, "p95_ms": 1.0, "max_ms": 1.0}
        },
        "quality_cases": quality_groups,
        "abstention_quality": {
            "cases": 3,
            "case_ids": ["a", "b", "c"],
            "expected_abstain_cases": 2,
            "predicted_abstain_cases": 2,
            "true_abstains": 1,
            "false_answers": 1,
            "false_abstains": 1,
            "passed": 1,
            "failed": 2,
            "accuracy": round(1 / 3, 4),
            "failed_case_ids": ["b", "c"],
            "by_cohort": {
                "abstain": {
                    "cases": 1,
                    "case_ids": ["a"],
                    "expected_abstain_cases": 1,
                    "predicted_abstain_cases": 1,
                    "true_abstains": 1,
                    "false_answers": 0,
                    "false_abstains": 0,
                    "passed": 1,
                    "failed": 0,
                    "accuracy": 1.0,
                    "failed_case_ids": [],
                },
                "name": {
                    "cases": 1,
                    "case_ids": ["b"],
                    "expected_abstain_cases": 1,
                    "predicted_abstain_cases": 0,
                    "true_abstains": 0,
                    "false_answers": 1,
                    "false_abstains": 0,
                    "passed": 0,
                    "failed": 1,
                    "accuracy": 0.0,
                    "failed_case_ids": ["b"],
                },
                "likes": {
                    "cases": 1,
                    "case_ids": ["c"],
                    "expected_abstain_cases": 0,
                    "predicted_abstain_cases": 1,
                    "true_abstains": 0,
                    "false_answers": 0,
                    "false_abstains": 1,
                    "passed": 0,
                    "failed": 1,
                    "accuracy": 0.0,
                    "failed_case_ids": ["c"],
                },
            },
        },
    }
    assert _parse_embedding_metrics_json(
        "EMBED_METRICS " + json.dumps(base)
    ) == base

    invalid = copy.deepcopy(base)
    invalid["abstention_quality"]["failed"] = 1
    assert _parse_embedding_metrics_json(
        "EMBED_METRICS " + json.dumps(invalid)
    ) is None

    invalid_cohort_totals = copy.deepcopy(base)
    invalid_cohort_totals["abstention_quality"]["by_cohort"]["likes"]["cases"] = 2
    assert _parse_embedding_metrics_json(
        "EMBED_METRICS " + json.dumps(invalid_cohort_totals)
    ) is None

    invalid_cohort_ids = copy.deepcopy(base)
    invalid_cohort_ids["abstention_quality"]["by_cohort"]["likes"]["case_ids"] = ["a"]
    assert _parse_embedding_metrics_json(
        "EMBED_METRICS " + json.dumps(invalid_cohort_ids)
    ) is None


def test_quality_metrics_parser_validates_pairwise_precedence_counts() -> None:
    pairwise = {
        "requested_pairs": 2,
        "candidate_pairs": 2,
        "eligible_pairs": 1,
        "signal_ranked_pairs": 1,
        "coverage_status": "measured",
        "baseline_hits": 0,
        "signal_hits": 1,
        "business_hits": 1,
        "baseline_accuracy": 0.0,
        "signal_accuracy": 1.0,
        "business_accuracy": 1.0,
        "signal_pair_coverage": 1.0,
    }
    valid = {
        "importance_k": 3,
        "importance_hits": 1,
        "importance_targets": 1,
        "importance_recall_at_k": 1.0,
        "importance_pairwise_precedence": {
            **pairwise,
            "signal_name": "importance",
            "by_signal": {"importance": pairwise},
        },
        "salience_contract": {
            "cases": 0,
            "passed": 0,
            "failed": 0,
            "accuracy": 0.0,
            "case_ids": [],
            "failed_case_ids": [],
        },
        "salience_scale": {
            "cases": 0,
            "passed": 0,
            "failed": 0,
            "accuracy": 0.0,
            "case_ids": [],
            "failed_case_ids": [],
        },
    }
    output = "QUALITY_METRICS " + json.dumps(valid)
    assert _parse_quality_metrics_json(output) == valid

    invalid = copy.deepcopy(valid)
    invalid["importance_pairwise_precedence"]["signal_hits"] = 2
    assert _parse_quality_metrics_json(
        "QUALITY_METRICS " + json.dumps(invalid)
    ) is None
    invalid_recall = copy.deepcopy(valid)
    invalid_recall["importance_pairwise_precedence"]["signal_hits"] = 1
    invalid_recall["importance_recall_at_k"] = 0.5
    assert _parse_quality_metrics_json(
        "QUALITY_METRICS " + json.dumps(invalid_recall)
    ) is None


def _load_embedding_evaluator_module():
    module_name = "_sora_embedding_evaluator_test"
    script_path = CORE_ROOT / "scripts" / "eval_embedding_chinese.py"
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def test_provider_eval_stats_keeps_case_quality_separate_from_request_performance() -> None:
    evaluator = _load_embedding_evaluator_module()
    stats = evaluator.ProviderEvalStats()
    stats.record("embedding", duration_ms=12.5, item_count=67, success=True)
    stats.record_quality_case("open_rewrite", "OPEN-03", False, cohort="abstain")
    stats.record_quality_case("open_rewrite", "OPEN-01", True, cohort="name")

    metrics = stats.as_dict()

    assert metrics["requests_total"] == 1
    assert metrics["embedding_inputs"] == 67
    assert metrics["latency_ms"]["embedding"] == {
        "count": 1,
        "p50_ms": 12.5,
        "p95_ms": 12.5,
        "max_ms": 12.5,
    }
    assert metrics["quality_cases"]["open_rewrite"] == {
        "cases": 2,
        "case_ids": ["OPEN-01", "OPEN-03"],
        "passed": 1,
        "failed": 1,
        "accuracy": 0.5,
        "failed_case_ids": ["OPEN-03"],
    }
    assert metrics["quality_cohorts"]["abstain"]["failed_case_ids"] == [
        "open_rewrite:OPEN-03"
    ]
    assert metrics["quality_cohorts"]["name"]["passed"] == 1


def test_embedding_eval_uses_dataset_and_reports_grouped_quality_without_network(
    monkeypatch, capsys
) -> None:
    evaluator = _load_embedding_evaluator_module()
    dataset = load_embedding_retrieval_dataset(
        REPO_ROOT / "evals" / "embedding_retrieval_cn_v1.json"
    )
    monkeypatch.setenv("SORA_EMBEDDING_API_KEY", "mock-key")
    monkeypatch.setenv("SORA_EMBEDDING_BASE_URL", "https://mock-provider.invalid/v1")
    monkeypatch.setenv("SORA_EMBEDDING_MODEL", "mock-model")
    monkeypatch.delenv("SORA_RERANK_MODEL", raising=False)
    monkeypatch.setenv("SORA_EMBEDDING_PROFILE", "mock-profile")

    fact_ids = [fact.id for fact in dataset.library_facts]
    dimensions = len(fact_ids) + 1

    def vector_for(label: str) -> list[float]:
        vector = [0.0] * dimensions
        if label != "abstain":
            vector[fact_ids.index(label)] = 1.0
        return vector

    query_labels = dataset.vector_expect
    text_vectors: dict[str, list[float]] = {}
    for case in dataset.fts_cases:
        text_vectors[case.query] = vector_for(query_labels[case.query])
        text_vectors[evaluator.encode_query_for_embedding(case.query)] = vector_for(
            query_labels[case.query]
        )
    for fact in dataset.facts:
        text_vectors[evaluator.encode_fact_for_embedding(fact)] = vector_for(fact.id)
    for fact in dataset.library_facts:
        text_vectors[evaluator.encode_fact_for_embedding(fact)] = vector_for(fact.id)

    rewrite_proto = {
        "new-name": "name-now",
        "old-name": "name-earliest",
        "coffee": "likes-now",
        "dislike-tea": "dislikes-now",
    }
    rewrite_proto.update({"job": "job", "pet": "pet", "season": "season"})
    abstain_proto = {"REWRITE-05": "age"}
    for case in dataset.rewrite_cases:
        prototype = rewrite_proto.get(str(case.expected), abstain_proto.get(case.id))
        target = next(
            (
                item
                for item in evaluator.PREDICATE_PROTOTYPES
                if item.id == prototype
            ),
            None,
        )
        text_vectors[case.query] = (
            vector_for(str(case.expected))
            if prototype in rewrite_proto.values()
            else vector_for("abstain")
        )
        if target is not None:
            for text in target.embed_texts:
                text_vectors[text] = (
                    vector_for(str(case.expected))
                    if prototype in rewrite_proto.values()
                    else vector_for("abstain")
                )

    for case in dataset.open_rewrite_cases:
        if case.id == "OPEN-01":
            text_vectors[case.query] = vector_for("old-name")
        else:
            text_vectors[case.query] = vector_for("abstain")
    for case in dataset.library_raw_cases:
        vector = vector_for(str(case.expected))
        text_vectors[case.query] = vector
        text_vectors[evaluator.encode_query_for_embedding(case.query)] = vector
    for fact in dataset.library_facts:
        text_vectors[evaluator.encode_fact_for_embedding(fact)] = vector_for(fact.id)

    def fake_embed(_base, _key, _model, texts, *, stats):
        stats.record("embedding", duration_ms=1.0, item_count=len(texts), success=True)
        return [text_vectors.get(text, vector_for("abstain")) for text in texts]

    monkeypatch.setattr(evaluator, "_embed", fake_embed)

    assert evaluator.main([]) == 0
    output = capsys.readouterr().out
    metrics_line = next(
        line for line in output.splitlines() if line.startswith("EMBED_METRICS ")
    )
    metrics = _parse_embedding_metrics_json(metrics_line)
    assert metrics is not None
    assert metrics["provider_profile"] == "mock-profile"
    assert metrics["requests_total"] == metrics["embedding_requests"] == 1
    assert metrics["quality_cases"]["fts"]["accuracy"] == 1.0
    assert metrics["quality_cases"]["fused"]["accuracy"] == 1.0
    assert metrics["quality_cases"]["vector_raw"]["accuracy"] == 1.0
    assert metrics["quality_cases"]["vector_policy"]["accuracy"] == 1.0
    assert metrics["quality_cases"]["rewrite"]["accuracy"] == 1.0
    assert metrics["quality_cases"]["open_rewrite"]["failed"] == 0
    assert metrics["quality_cases"]["open_rewrite"]["accuracy"] == 1.0
    assert metrics["quality_cases"]["library_raw"]["accuracy"] == 1.0
    assert "name" in metrics["quality_cohorts"]
    assert "abstain" in metrics["quality_cohorts"]
    abstention = metrics["abstention_quality"]
    assert abstention["false_answers"] == 0
    assert abstention["false_abstains"] == 0
    assert abstention["accuracy"] == 1.0
    assert abstention["by_cohort"]["abstain"]["accuracy"] == 1.0
    assert "mock-key" not in output
    assert "mock-provider.invalid" not in output


@pytest.mark.parametrize("duplicate_exemplars", [False, True])
def test_embedding_eval_dry_run_is_network_free_and_reports_request_plan(
    monkeypatch, capsys, duplicate_exemplars
) -> None:
    from collections import Counter
    from dataclasses import replace

    evaluator = _load_embedding_evaluator_module()
    prototypes = evaluator.PREDICATE_PROTOTYPES
    if duplicate_exemplars:
        prototypes = tuple(
            replace(item, exemplars=(*item.exemplars, item.canonical_query, *item.exemplars))
            for item in prototypes
        )
        monkeypatch.setattr(evaluator, "PREDICATE_PROTOTYPES", prototypes)
    # Read declarations, not embed_texts or the planner, for the uniqueness oracle.
    expected_prototypes = Counter(
        text for item in prototypes for text in {item.canonical_query, *item.exemplars}
    )
    observed_groups = {}
    build_groups = evaluator._embedding_input_groups

    def capture_groups(*args, **kwargs):
        groups = build_groups(*args, **kwargs)
        observed_groups.update(groups)
        return groups

    monkeypatch.setattr(evaluator, "_embedding_input_groups", capture_groups)
    monkeypatch.delenv("SORA_EMBEDDING_API_KEY", raising=False)
    monkeypatch.delenv("SORA_EMBEDDING_BASE_URL", raising=False)
    monkeypatch.delenv("SORA_EMBEDDING_MODEL", raising=False)
    monkeypatch.delenv("SORA_RERANK_MODEL", raising=False)

    def fail_network(*_args, **_kwargs):
        pytest.fail("dry-run attempted a Provider request")

    monkeypatch.setattr(evaluator, "_post", fail_network)

    assert evaluator.main(["--dry-run"]) == 0
    output = capsys.readouterr().out
    plan_line = next(
        line for line in output.splitlines() if line.startswith("EMBED_PLAN ")
    )
    plan = json.loads(plan_line.removeprefix("EMBED_PLAN "))
    assert Counter(observed_groups["proto_texts"]) == expected_prototypes
    dataset = load_embedding_retrieval_dataset(
        REPO_ROOT / "evals" / "embedding_retrieval_cn_v1.json"
    )
    assert Counter(observed_groups["labels"]) == Counter({fact.object for fact in dataset.facts})
    # Exercise the real batching consumer with an in-memory transport. This checks
    # planning against observable request payloads, not a second copy of its arithmetic.
    payloads = []

    def capture_post(_url, _key, payload, *, stats, operation, item_count):
        assert operation == "embedding"
        assert item_count == len(payload["input"])
        payloads.append(list(payload["input"]))
        return {
            "data": [
                {"index": index, "embedding": [1.0, 0.0]}
                for index in range(item_count)
            ]
        }

    monkeypatch.setattr(evaluator, "_post", capture_post)
    inputs = [text for group in observed_groups.values() for text in group]
    vectors = evaluator._embed(
        "https://provider.invalid/v1", "test-key", "test-model", inputs,
        stats=evaluator.ProviderEvalStats(),
    )
    assert [text for payload in payloads for text in payload] == inputs
    assert len(vectors) == plan["embedding_inputs"] == len(inputs)
    assert plan["embedding_batch_size"] == 32
    assert plan["embedding_batches"] == [len(payload) for payload in payloads]
    assert plan["embedding_batches"][:2] == [32, 32]
    assert 1 <= plan["embedding_batches"][-1] <= 32
    assert plan["embedding_requests"] == len(payloads) == 3
    assert plan["request_upper_bound"] == 3
    assert plan["rerank_enabled"] is False
    assert plan["rerank_cases"] == 0
    assert plan["quality_groups"] == {
        "fts": 6,
        "fused": 6,
        "vector_raw": 6,
        "vector_policy": 6,
        "rewrite": 10,
        "open_rewrite": 7,
        "library_raw": 3,
    }
    assert plan["expected_abstain_cases"] == {
        "fts": 2,
        "vector": 2,
        "rewrite": 2,
        "open_rewrite": 6,
        "library_raw": 2,
    }


def test_embedding_eval_request_budget_fails_before_network(monkeypatch, capsys) -> None:
    evaluator = _load_embedding_evaluator_module()
    monkeypatch.delenv("SORA_EMBEDDING_API_KEY", raising=False)
    monkeypatch.delenv("SORA_EMBEDDING_BASE_URL", raising=False)
    monkeypatch.delenv("SORA_EMBEDDING_MODEL", raising=False)
    monkeypatch.delenv("SORA_RERANK_MODEL", raising=False)

    def fail_network(*_args, **_kwargs):
        pytest.fail("request budget check attempted a Provider request")

    monkeypatch.setattr(evaluator, "_post", fail_network)
    monkeypatch.setenv("SORA_EVAL_MAX_PROVIDER_REQUESTS", "2")

    assert evaluator.main(["--dry-run"]) == 2
    assert "PROVIDER_BUDGET_FAIL" in capsys.readouterr().out


def test_provider_budget_refusal_is_reported_as_skip() -> None:
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(
            command,
            2,
            stdout="FTS_GATE pass\nPROVIDER_BUDGET_FAIL request_upper_bound=9 max_requests=3\n",
            stderr="",
        )

    report = run_evaluations(
        selected=("embedding-chinese-provider",),
        include_providers=True,
        env={
            "SORA_EMBEDDING_API_KEY": FAKE_PROVIDER_KEY,
            "SORA_EMBEDDING_BASE_URL": "https://example.invalid/v1",
            "SORA_EMBEDDING_MODEL": "test-model",
        },
        run=fake_run,
    )
    result = report["evaluations"][0]
    assert len(calls) == 1
    assert result["status"] == "SKIP"
    assert result["passed"] == result["failed"] == 0
    assert result["skipped"] == 1
    assert "budget exceeded" in result["skip_reason"]


def test_open_retrieval_provider_case_parser_is_content_free() -> None:
    output = "\n".join(
        [
            "PASS OPEN-P01 cohort=known_paraphrase",
            "FAIL OPEN-T01 cohort=temporal_conflict stages=final_selection,temporal_selection",
            "OPEN_EMBED_METRICS {}",
        ]
    )

    assert _parse_open_retrieval_lines(output) == [
        {
            "id": "OPEN-P01",
            "status": "PASS",
            "name": "cohort=known_paraphrase",
            "detail": None,
        },
        {
            "id": "OPEN-T01",
            "status": "FAIL",
            "name": "cohort=temporal_conflict stages=final_selection,temporal_selection",
            "detail": "cohort=temporal_conflict stages=final_selection,temporal_selection",
        },
    ]
    assert _parse_open_retrieval_lines("SKIP OPEN-P01 reason=unconfigured") == []


def test_open_retrieval_provider_metrics_parser_validates_catalog_identity() -> None:
    metrics = {
        "metric_mode": "open_memory_retrieval_v1",
        "dataset_id": "sora-memory-retrieval-open-cn-v1",
        "dataset_version": 1,
        "dataset_case_count": 36,
        "evaluator_version": 1,
        "cases": 36,
        "passed": 36,
        "failed": 0,
        "accuracy": 1.0,
        "answerable_cases": 26,
        "answerable_targets": 26,
        "candidate_recall_at_5": 1.0,
        "final_recall_at_5": 1.0,
        "false_answer_rate": 0.0,
        "temporal_consistency": 1.0,
        "trace_completeness": 1.0,
        "by_cohort": {},
        "importance_pairwise": {
            "requested_pairs": 2,
            "candidate_pairs": 2,
            "eligible_pairs": 2,
            "business_hits": 2,
            "eligible_pair_coverage": 1.0,
            "business_accuracy": 1.0,
        },
        "acceptance_thresholds": {"final_recall_at_5": 0.9},
        "acceptance": {"final_recall_at_5": True},
        "accepted": True,
        "retrieval_profile": "provider-semantic-prototype",
        "provider": "configured",
        "provider_profile": "example.invalid",
        "embedding_model": "test-model",
        "embedding_dim": 3,
        "semantic_rewrite_cases": 14,
        "embedding_inputs": 50,
        "embedding_batches": [32, 18],
        "request_upper_bound": 2,
        "requests_total": 2,
        "embedding_requests": 2,
        "failed_requests": 0,
        "failed_case_ids": [],
        "failure_samples": [],
        "case_diagnostics": [
            {
                "id": f"OPEN-P{index:02d}",
                "cohort": "known_paraphrase",
                "passed": True,
                "failed_stages": [],
                "checks": [],
            }
            for index in range(1, 37)
        ],
    }
    output = "OPEN_EMBED_METRICS " + json.dumps(metrics)

    assert (
        _parse_open_embedding_metrics_json(
            output,
            expected_dataset_id="sora-memory-retrieval-open-cn-v1",
            expected_dataset_version=1,
            expected_dataset_case_count=36,
        )
        == metrics
    )
    assert (
        _parse_open_embedding_metrics_json(
            output,
            expected_dataset_id="wrong-dataset",
            expected_dataset_version=1,
            expected_dataset_case_count=36,
        )
        is None
    )
    invalid = copy.deepcopy(metrics)
    invalid["requests_total"] = 1
    assert _parse_open_embedding_metrics_json("OPEN_EMBED_METRICS " + json.dumps(invalid)) is None


def test_open_retrieval_provider_is_registered_and_budget_skip_is_reported() -> None:
    provider_id = "c1-open-memory-retrieval-provider"
    spec = next(item for item in EVALUATIONS if item.id == provider_id)
    case_lines = [
        f"PASS OPEN-P{index:02d} cohort=known_paraphrase"
        for index in range(1, 37)
    ]
    metrics = {
        "metric_mode": "open_memory_retrieval_v1",
        "dataset_id": "sora-memory-retrieval-open-cn-v1",
        "dataset_version": 1,
        "dataset_case_count": 36,
        "evaluator_version": 1,
        "cases": 36,
        "passed": 36,
        "failed": 0,
        "accuracy": 1.0,
        "answerable_cases": 26,
        "answerable_targets": 26,
        "candidate_recall_at_5": 1.0,
        "final_recall_at_5": 1.0,
        "false_answer_rate": 0.0,
        "temporal_consistency": 1.0,
        "trace_completeness": 1.0,
        "by_cohort": {},
        "importance_pairwise": {
            "requested_pairs": 2,
            "candidate_pairs": 2,
            "eligible_pairs": 2,
            "business_hits": 2,
            "eligible_pair_coverage": 1.0,
            "business_accuracy": 1.0,
        },
        "acceptance_thresholds": {"final_recall_at_5": 0.9},
        "acceptance": {"final_recall_at_5": True},
        "accepted": True,
        "retrieval_profile": "provider-semantic-prototype",
        "provider": "configured",
        "provider_profile": "example.invalid",
        "embedding_model": "test-model",
        "embedding_dim": 3,
        "semantic_rewrite_cases": 14,
        "embedding_inputs": 50,
        "embedding_batches": [32, 18],
        "request_upper_bound": 2,
        "requests_total": 2,
        "embedding_requests": 2,
        "failed_requests": 0,
        "failed_case_ids": [],
        "failure_samples": [],
        "case_diagnostics": [
            {
                "id": f"OPEN-P{index:02d}",
                "cohort": "known_paraphrase",
                "passed": True,
                "failed_stages": [],
                "checks": [],
            }
            for index in range(1, 37)
        ],
    }

    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(
            command,
            0,
            stdout="\n".join(
                [
                    *case_lines,
                    "OPEN_EMBED_METRICS " + json.dumps(metrics),
                ]
            ),
            stderr="",
        )

    report = run_evaluations(
        selected=(provider_id,),
        include_providers=True,
        env={
            "SORA_EMBEDDING_API_KEY": FAKE_PROVIDER_KEY,
            "SORA_EMBEDDING_BASE_URL": "https://example.invalid/v1",
            "SORA_EMBEDDING_MODEL": "test-model",
        },
        run=fake_run,
    )
    result = report["evaluations"][0]
    assert spec.external_provider is True
    assert result["status"] == "PASS"
    assert result["passed"] == result["expected_cases"] == 36
    assert result["dataset_id"] == "sora-memory-retrieval-open-cn-v1"

    def budget_run(command, **kwargs):
        return subprocess.CompletedProcess(
            command,
            2,
            stdout=(
                "OPEN_EMBED_PLAN {}\n"
                "PROVIDER_BUDGET_FAIL request_upper_bound=2 max_requests=1\n"
            ),
            stderr="",
        )

    budget_report = run_evaluations(
        selected=(provider_id,),
        include_providers=True,
        env={
            "SORA_EMBEDDING_API_KEY": FAKE_PROVIDER_KEY,
            "SORA_EMBEDDING_BASE_URL": "https://example.invalid/v1",
            "SORA_EMBEDDING_MODEL": "test-model",
        },
        run=budget_run,
    )
    budget_result = budget_report["evaluations"][0]
    assert budget_result["status"] == "SKIP"
    assert budget_result["failed"] == 0
    assert budget_result["skipped"] == 1


def test_open_retrieval_offline_profile_gates_and_keeps_abstain_veto() -> None:
    """The zero-Provider lexical path is a gate, and passing it must not cost abstention.

    Widening eligibility to raise recall is exactly how the abstain safety gets
    punched through, so the recall assertions are only meaningful next to the
    veto assertions: 10/10 unanswerable cases still select nothing.
    """
    evaluation_id = "c1-open-memory-retrieval-quality"
    report = run_evaluations(selected=(evaluation_id,))

    result = report["evaluations"][0]
    assert result["diagnostic_only"] is False
    assert result["status"] == "PASS"
    assert result["failure_detail"] is None
    assert result["failed"] == 0
    assert result["passed"] == 36
    assert result["expected_cases"] == 36
    assert result["dataset_id"] == "sora-memory-retrieval-open-cn-v1"

    metrics = result["metrics"]
    assert metrics["provider"] == "disabled"
    assert metrics["retrieval_profile"] == "offline-lexical"
    assert metrics["accuracy"] == 1.0
    assert metrics["final_recall_at_5"] == 1.0
    assert metrics["candidate_recall_at_5"] == 1.0
    assert metrics["predicate_accuracy"] == 1.0
    assert metrics["temporal_consistency"] == 1.0
    assert metrics["trace_completeness"] == 1.0
    assert metrics["importance_pairwise"]["business_accuracy"] == 1.0
    assert metrics["importance_pairwise"]["eligible_pair_coverage"] == 1.0
    assert metrics["accepted"] is True
    assert all(metrics["acceptance"].values())
    # The veto half of the contract.
    assert metrics["false_answer_rate"] == 0.0
    assert metrics["false_answers"] == 0
    assert metrics["abstain_cases"] == 10

    assert _parse_open_retrieval_metrics_json(
        "OPEN_RETRIEVAL_METRICS " + json.dumps(metrics),
        expected_dataset_id="sora-memory-retrieval-open-cn-v1",
        expected_dataset_version=1,
        expected_dataset_case_count=36,
    ) == metrics
    assert report["summary"]["failed"] == 0
    assert report["summary"]["diagnostic"] == 0
    assert report["summary"]["passed"] == 1


def test_embedding_response_is_reordered_by_index_and_rejects_bad_rows(monkeypatch) -> None:
    evaluator = _load_embedding_evaluator_module()

    def reordered_post(*_args, **_kwargs):
        return {
            "data": [
                {"index": 1, "embedding": [0.0, 1.0]},
                {"index": 0, "embedding": [1.0, 0.0]},
            ]
        }

    monkeypatch.setattr(evaluator, "_post", reordered_post)
    assert evaluator._embed(
        "https://provider.invalid/v1", "test-key", "test-model", ["a", "b"],
        stats=evaluator.ProviderEvalStats(),
    ) == [[1.0, 0.0], [0.0, 1.0]]

    def duplicate_index_post(*_args, **_kwargs):
        return {
            "data": [
                {"index": 0, "embedding": [1.0, 0.0]},
                {"index": 0, "embedding": [0.0, 1.0]},
            ]
        }

    monkeypatch.setattr(evaluator, "_post", duplicate_index_post)
    with pytest.raises(ValueError, match="indexes must be unique"):
        evaluator._embed(
            "https://provider.invalid/v1", "test-key", "test-model", ["a", "b"],
            stats=evaluator.ProviderEvalStats(),
        )


def test_provider_embedding_batches_with_runtime_cap(monkeypatch) -> None:
    evaluator = _load_embedding_evaluator_module()
    from sora.ports.embedding import EMBED_BATCH_SIZE

    request_sizes: list[int] = []

    def fake_post(_url, _key, payload, *, stats, operation, item_count):
        assert operation == "embedding"
        assert item_count == len(payload["input"])
        request_sizes.append(item_count)
        stats.record(operation, duration_ms=1.0, item_count=item_count, success=True)
        return {
            "data": [
                {"index": index, "embedding": [float(index), 1.0]}
                for index in reversed(range(item_count))
            ]
        }

    monkeypatch.setattr(evaluator, "_post", fake_post)
    stats = evaluator.ProviderEvalStats()
    texts = [f"text-{index}" for index in range(EMBED_BATCH_SIZE + 2)]

    vectors = evaluator._embed(
        "https://provider.invalid/v1",
        "test-key",
        "test-model",
        texts,
        stats=stats,
    )

    assert request_sizes == [EMBED_BATCH_SIZE, 2]
    assert len(vectors) == EMBED_BATCH_SIZE + 2
    assert vectors[0] == [0.0, 1.0]
    assert vectors[-1] == [1.0, 1.0]
    assert stats.as_dict()["embedding_requests"] == 2
    assert stats.as_dict()["embedding_inputs"] == EMBED_BATCH_SIZE + 2


def test_provider_embedding_rejects_values_outside_float32_storage_range(monkeypatch) -> None:
    evaluator = _load_embedding_evaluator_module()

    monkeypatch.setattr(
        evaluator,
        "_post",
        lambda *_args, **_kwargs: {
            "data": [{"index": 0, "embedding": [1e100, 0.0]}]
        },
    )

    with pytest.raises(ValueError, match="finite float32-compatible"):
        evaluator._embed(
            "https://provider.invalid/v1",
            "test-key",
            "test-model",
            ["a"],
            stats=evaluator.ProviderEvalStats(),
        )


def test_provider_request_failures_do_not_echo_url_or_credentials(monkeypatch) -> None:
    evaluator = _load_embedding_evaluator_module()
    stats = evaluator.ProviderEvalStats()

    def fail_request(*_args, **_kwargs):
        raise URLError("https://user:secret@provider.invalid/path?token=secret")

    monkeypatch.setattr(evaluator.urllib.request, "urlopen", fail_request)
    with pytest.raises(RuntimeError, match="embedding request failed \\(URLError\\)") as error:
        evaluator._post(
            "https://user:secret@provider.invalid/path?token=secret",
            "secret",
            {},
            stats=stats,
            operation="embedding",
        )
    assert "secret" not in str(error.value)
    assert stats.failed_requests == 1


def test_repo_relative_script_path_cannot_escape_repository() -> None:
    spec = EvaluationSpec(
        id="outside-script",
        title="Rejected path traversal",
        version="1",
        component="TEST",
        script_path="../outside.py",
        output_parser="c0-lines",
    )

    with pytest.raises(ValueError, match="outside the repository"):
        _command_for(spec, None)


def test_provider_evaluations_skip_without_explicit_opt_in_even_when_configured() -> None:
    calls = []
    report = run_evaluations(
        selected=("embedding-chinese-provider",),
        env={
            "SORA_EMBEDDING_API_KEY": CONFIGURED_PROVIDER_KEY,
            "SORA_EMBEDDING_BASE_URL": "https://example.invalid/v1",
            "SORA_EMBEDDING_MODEL": "embedding-model",
        },
        run=lambda *args, **kwargs: calls.append((args, kwargs)),
    )

    result = report["evaluations"][0]
    assert result["status"] == "SKIP"
    assert "explicit --include-provider" in result["skip_reason"]
    assert calls == []


def test_provider_evaluation_skips_when_opted_in_but_unconfigured() -> None:
    calls = []
    report = run_evaluations(
        selected=("embedding-chinese-provider",),
        include_providers=True,
        env={},
        run=lambda *args, **kwargs: calls.append((args, kwargs)),
    )

    result = report["evaluations"][0]
    assert result["status"] == "SKIP"
    assert "SORA_EMBEDDING_API_KEY" in result["skip_reason"]
    assert calls == []


def test_offline_case_output_is_counted_and_secrets_are_redacted(monkeypatch) -> None:
    monkeypatch.setattr("sora.evaluation._git_revision", lambda: "abc123")

    def fake_run(*args, **kwargs):
        assert kwargs["cwd"] == CORE_ROOT
        assert kwargs["capture_output"] is True
        secret = REDACTION_PROBE_SECRET
        return subprocess.CompletedProcess(
            args[0],
            0,
            stdout="PASS  CN-01 召回称呼\nFAIL  CN-02 改写称呼  old assertion remained\n",
            stderr=(
                f"provider key must not appear: {secret}; "
                f"url={quote(secret, safe='')}; "
                f"b64={base64.b64encode(secret.encode('ascii')).decode('ascii')}"
            ),
        )

    report = run_evaluations(
        selected=("c0-chinese-offline",),
        env={"SORA_OPENAI_API_KEY": REDACTION_PROBE_SECRET},
        run=fake_run,
    )

    result = report["evaluations"][0]
    assert report["git_revision"] == "abc123"
    assert result["status"] == "FAIL"
    assert result["passed"] == 1
    assert result["failed"] == 1
    assert result["cases"][1]["id"] == "CN-02"
    assert result["cases"][1]["detail"] == "改写称呼  old assertion remained"
    assert REDACTION_PROBE_SECRET not in result["stderr"]
    assert quote(REDACTION_PROBE_SECRET, safe="") not in result["stderr"]
    assert (
        base64.b64encode(REDACTION_PROBE_SECRET.encode("ascii")).decode("ascii")
        not in result["stderr"]
    )
    assert "[REDACTED]" in result["stderr"]


def test_pytest_suite_is_reported_as_individual_junit_cases(monkeypatch) -> None:
    monkeypatch.setattr("sora.evaluation._git_revision", lambda: "abc123")

    def fake_run(command, **kwargs):
        assert command[command.index("-c") + 1] == str(CORE_ROOT / "pyproject.toml")
        report_arg = next(arg for arg in command if arg.startswith("--junitxml="))
        report_path = Path(report_arg.split("=", 1)[1])
        report_path.write_text(
            """<testsuites><testsuite tests="3" failures="1" skipped="1">
            <testcase classname="test_memory_retrieval" name="test_keeps_source">
            </testcase><testcase classname="test_memory_retrieval" name="test_no_leak">
            <failure message="inactive evidence leaked">assert []</failure>
            </testcase><testcase classname="test_memory_retrieval" name="test_optional">
            <skipped message="fixture unavailable" /></testcase></testsuite></testsuites>""",
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(command, 0, stdout="3 tests collected", stderr="")

    report = run_evaluations(
        selected=("c1-memory-retrieval-contract",), env={}, run=fake_run
    )
    evaluation = report["evaluations"][0]
    assert evaluation["status"] == "FAIL"
    assert evaluation["passed"] == 1
    assert evaluation["failed"] == 1
    assert evaluation["skipped"] == 1
    assert evaluation["cases"][1]["id"].endswith("::test_no_leak")
    assert evaluation["cases"][1]["detail"] == "inactive evidence leaked"


def test_empty_registered_output_cannot_pass_an_evaluation() -> None:
    spec = EvaluationSpec(
        id="unmapped-cli",
        title="CLI with an unsupported parser",
        version="1",
        component="TEST",
        script="eval_c0_chinese.py",
        output_parser="not-registered",
    )
    result = _run_one(
        spec,
        env={},
        include_providers=False,
        run=lambda command, **kwargs: subprocess.CompletedProcess(
            command, 0, stdout="command succeeded without case output", stderr=""
        ),
    )
    assert result["status"] == "FAIL"
    assert "no cases parsed" in result["failure_detail"]


def test_unknown_evaluation_id_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown evaluation"):
        run_evaluations(selected=("not-registered",), env={})


def test_provider_evaluation_runs_only_after_opt_in_with_config(monkeypatch) -> None:
    monkeypatch.setattr("sora.evaluation._git_revision", lambda: "abc123")
    calls = []

    def fake_run(*args, **kwargs):
        calls.append(args[0])
        metrics = {
            "dataset_id": "sora-embedding-retrieval-cn-v1",
            "dataset_version": 3,
            "dataset_case_count": 32,
            "provider_profile": "test",
            "embedding_model": "test-model",
            "rerank_model": None,
            "requests_total": 1,
            "failed_requests": 0,
            "embedding_requests": 1,
            "rerank_requests": 0,
            "embedding_inputs": 3,
            "rerank_documents": 0,
            "embedding_dim": [3],
            "latency_ms": {
                "embedding": {
                    "count": 1,
                    "p50_ms": 1.0,
                    "p95_ms": 1.0,
                    "max_ms": 1.0,
                }
            },
            "quality_cases": {
                group: {
                    "cases": 1,
                    "case_ids": [f"{group}-01"],
                    "passed": 1,
                    "failed": 0,
                    "accuracy": 1.0,
                    "failed_case_ids": [],
                }
                for group in (
                    "fts",
                    "fused",
                    "vector_raw",
                    "vector_policy",
                    "rewrite",
                    "open_rewrite",
                    "library_raw",
                )
            },
        }
        output = "\n".join(
            [
                "FTS_GATE pass",
                "FUSED_GATE pass",
                "VECTOR_RAW_GATE pass",
                "VECTOR_GATE pass",
                "VECTOR_REWRITE_GATE pass",
                "VECTOR_OPEN_REWRITE_GATE pass",
                "VECTOR_LIBRARY_RAW_GATE pass",
                "EMBED_METRICS " + json.dumps(metrics),
            ]
        )
        return subprocess.CompletedProcess(args[0], 0, stdout=output, stderr="")

    report = run_evaluations(
        selected=("embedding-chinese-provider",),
        include_providers=True,
        env={
            "SORA_EMBEDDING_API_KEY": FAKE_PROVIDER_KEY,
            "SORA_EMBEDDING_BASE_URL": "https://example.invalid/v1",
            "SORA_EMBEDDING_MODEL": "test-model",
        },
        run=fake_run,
    )

    result = report["evaluations"][0]
    assert len(calls) == 1
    assert result["external_provider"] is True
    assert result["status"] == "PASS"
    assert result["passed"] == 7
    assert result["metrics"]["provider_profile"] == "test"
    assert result["metrics"]["quality_cases"]["fts"]["passed"] == 1
    assert result["version"] == "4"
    assert result["dataset_id"] == "sora-embedding-retrieval-cn-v1"
    assert result["dataset_version"] == 3
    assert result["dataset_case_count"] == 32
    assert result["expected_cases"] == result["passed"] == 7




def test_memory_quality_script_reports_metrics_without_gating_on_importance() -> None:
    quality_spec = next(spec for spec in EVALUATIONS if spec.id == "c1-memory-retrieval-quality")
    case_lines = [f"PASS  RET-{index:02d}  case" for index in range(1, 16)]
    metrics = {
        "dataset_id": "sora-memory-retrieval-cn-v1",
        "dataset_version": 11,
        "cases": 15,
        "strict_accuracy": 1.0,
        "hit_at_1": 1.0,
        "recall_at_5": 1.0,
        "mrr": 1.0,
        "abstain_accuracy": 1.0,
        "importance_k": 3,
        "importance_recall_at_k": 0.0,
        "importance_hits": 0,
        "importance_targets": 1,
        "importance_pairwise_precedence": {
            "signal_name": "explicit_importance",
            "by_signal": {
                "explicit_importance": {
                    "requested_pairs": 0,
                    "candidate_pairs": 0,
                    "eligible_pairs": 0,
                    "signal_ranked_pairs": 0,
                    "coverage_status": "unconfigured",
                    "baseline_hits": 0,
                    "signal_hits": 0,
                    "business_hits": 0,
                    "baseline_accuracy": None,
                    "signal_accuracy": None,
                    "business_accuracy": None,
                    "signal_pair_coverage": None,
                }
            },
            "requested_pairs": 0,
            "candidate_pairs": 0,
            "eligible_pairs": 0,
            "signal_ranked_pairs": 0,
            "coverage_status": "unconfigured",
            "baseline_hits": 0,
            "signal_hits": 0,
            "business_hits": 0,
            "baseline_accuracy": None,
            "signal_accuracy": None,
            "business_accuracy": None,
            "signal_pair_coverage": None,
        },
        "salience_contract_version": 3,
        "salience_contract": {
            "cases": 0,
            "passed": 0,
            "failed": 0,
            "accuracy": 0.0,
            "case_ids": [],
            "failed_case_ids": [],
        },
        "salience_scale": {
            "cases": 0,
            "passed": 0,
            "failed": 0,
            "accuracy": 0.0,
            "case_ids": [],
            "failed_case_ids": [],
            "results": [],
        },
        "retrieval_stages": {"error_examples": []},
    }

    def fake_run(command, **kwargs):
        assert Path(command[-1]).resolve() == REPO_ROOT / "scripts" / "eval_memory_quality.py"
        return subprocess.CompletedProcess(
            command,
            0,
            stdout="\n".join(
                [*case_lines, "QUALITY_METRICS " + json.dumps(metrics)]
            ),
            stderr="",
        )

    report = run_evaluations(
        selected=(quality_spec.id,),
        env={},
        run=fake_run,
    )
    result = report["evaluations"][0]
    assert result["status"] == "PASS"
    assert result["passed"] == 15
    assert result["dataset_id"] == "sora-memory-retrieval-cn-v1"
    assert result["dataset_version"] == 11
    assert quality_spec.version == "22"
    assert result["expected_cases"] == 15
    assert result["diagnostic_metrics"] == [
        "importance_k",
        "importance_recall_at_k",
        "importance_pairwise_precedence",
        "retrieval_stages",
        "context_budget",
        "runtime_context_budget",
    ]
    assert result["metrics"] == metrics


@pytest.mark.parametrize(
    ("field", "wrong_value"),
    [
        ("dataset_id", "sora-memory-retrieval-cn-other"),
        ("dataset_version", 6),
        ("cases", 12),
    ],
)
def test_memory_quality_metrics_must_match_catalog_dataset_identity_and_count(
    field: str, wrong_value: object
) -> None:
    quality_spec = next(
        spec for spec in EVALUATIONS if spec.id == "c1-memory-retrieval-quality"
    )
    metrics = {
        "dataset_id": "sora-memory-retrieval-cn-v1",
        "dataset_version": 11,
        "cases": 15,
        "strict_accuracy": 1.0,
        "hit_at_1": 1.0,
        "recall_at_5": 1.0,
        "mrr": 1.0,
        "abstain_accuracy": 1.0,
        "importance_k": 3,
        "importance_hits": 0,
        "importance_targets": 1,
        "importance_recall_at_k": 0.0,
        "importance_pairwise_precedence": {
            "signal_name": "explicit_importance",
            "by_signal": {
                "explicit_importance": {
                    "requested_pairs": 0,
                    "candidate_pairs": 0,
                    "eligible_pairs": 0,
                    "signal_ranked_pairs": 0,
                    "coverage_status": "unconfigured",
                    "baseline_hits": 0,
                    "signal_hits": 0,
                    "business_hits": 0,
                    "baseline_accuracy": None,
                    "signal_accuracy": None,
                    "business_accuracy": None,
                    "signal_pair_coverage": None,
                }
            },
            "requested_pairs": 0,
            "candidate_pairs": 0,
            "eligible_pairs": 0,
            "signal_ranked_pairs": 0,
            "coverage_status": "unconfigured",
            "baseline_hits": 0,
            "signal_hits": 0,
            "business_hits": 0,
            "baseline_accuracy": None,
            "signal_accuracy": None,
            "business_accuracy": None,
            "signal_pair_coverage": None,
        },
        "salience_contract_version": 3,
        "salience_contract": {
            "cases": 0,
            "passed": 0,
            "failed": 0,
            "accuracy": 0.0,
            "case_ids": [],
            "failed_case_ids": [],
        },
        "salience_scale": {
            "cases": 0,
            "passed": 0,
            "failed": 0,
            "accuracy": 0.0,
            "case_ids": [],
            "failed_case_ids": [],
            "results": [],
        },
        "retrieval_stages": {"error_examples": []},
    }
    metrics[field] = wrong_value

    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(
            command,
            0,
            stdout="\n".join(
                [
                    *(
                        f"PASS  RET-{index:02d}  case"
                        for index in range(1, quality_spec.expected_cases + 1)
                    ),
                    "QUALITY_METRICS " + json.dumps(metrics),
                ]
            ),
            stderr="",
        )

    report = run_evaluations(
        selected=(quality_spec.id,),
        env={},
        run=fake_run,
    )

    result = report["evaluations"][0]
    assert result["status"] == "FAIL"
    assert field in result["failure_detail"]


def test_eval_all_memory_quality_reports_stable_temporal_case_and_metrics(tmp_path) -> None:
    report_path = tmp_path / "memory-quality-report.json"
    # Bounded through the repository's own helper rather than a raw
    # subprocess.run. Two reasons, both measured on this machine:
    #
    # - The old `timeout=120` had ~11s of headroom over an observed 109s
    #   standalone run, so a loaded machine (the full suite runs this after
    #   ~2200 other tests) tipped it over and the gate reported a red that no
    #   code change had caused. A wall-clock deadline sized from one quiet run
    #   is exactly the flaky assertion AGENTS.md warns against.
    # - `subprocess.run(..., timeout=)` kills the direct child only. The
    #   deadline is not really the deadline if a descendant keeps running.
    completed = run_bounded(
        [
            sys.executable,
            str(CORE_ROOT / "scripts" / "eval_all.py"),
            "--only",
            "c1-memory-retrieval-quality",
            "--json-out",
            str(report_path),
        ],
        cwd=CORE_ROOT,
        timeout_s=600,
    )

    assert not completed.timed_out, (
        "the offline C1 evaluation hit its deadline; the gate must report that "
        "as itself, not as a quality regression:\n"
        + completed.stdout[-2000:]
        + completed.stderr[-2000:]
    )
    assert completed.returncode == 0, completed.stdout + "\n" + completed.stderr
    assert "EVAL_ALL_OK" in completed.stdout
    report = json.loads(report_path.read_text(encoding="utf-8"))
    evaluation = report["evaluations"][0]
    assert evaluation["id"] == "c1-memory-retrieval-quality"
    assert evaluation["status"] == "PASS"
    assert evaluation["passed"] == evaluation["expected_cases"] == 15
    assert evaluation["dataset_id"] == "sora-memory-retrieval-cn-v1"
    assert evaluation["dataset_version"] == 11
    assert evaluation["version"] == "22"
    assert evaluation["diagnostic_metrics"] == [
        "importance_k",
        "importance_recall_at_k",
        "importance_pairwise_precedence",
        "retrieval_stages",
        "context_budget",
        "runtime_context_budget",
    ]
    assert len(evaluation["cases"]) == 15
    assert all(case["status"] == "PASS" for case in evaluation["cases"])
    assert "PREFETCH_STRESS_OK user_predicate 64 candidates" in evaluation["stdout"]
    assert "PREFETCH_STRESS_OK entity_exact 64 candidates" in evaluation["stdout"]
    assert "PREFETCH_STRESS_OK fts_literal 64 candidates" in evaluation["stdout"]
    assert (
        "PREFETCH_BM25_OK fts_literal 70 tied candidates including tombstone decoy"
        in evaluation["stdout"]
    )
    assert "SALIENCE_CONTRACT_OK 29/29" in evaluation["stdout"]
    assert "SALIENCE_SCALE_OK 1/1" in evaluation["stdout"]
    assert "RUNTIME_CONTEXT_TRACE_OK 2 profiles" in evaluation["stdout"]
    assert any(
        case["id"] == "RET-02" and case["status"] == "PASS"
        for case in evaluation["cases"]
    )
    metrics = evaluation["metrics"]
    assert metrics["cases"] == 15
    assert metrics["strict_accuracy"] == 1.0
    vector_rerank = metrics["retrieval_stages"]["vector_rerank"]
    assert vector_rerank["cases"] == vector_rerank["passed"] == 5
    assert vector_rerank["failed"] == 0
    assert vector_rerank["candidate_scope"]["passed"] == 4
    assert vector_rerank["vector_rerank"]["passed"] == 2
    assert vector_rerank["salience_precedence"]["passed"] == 1
    context_budget = metrics["retrieval_stages"]["context_budget"]
    assert context_budget["profile_ids"] == ["default", "stress"]
    assert context_budget["profiles"]["default"]["context_recall"] == 1.0
    assert context_budget["profiles"]["stress"]["context_recall"] == 1.0
    assert context_budget["profiles"]["stress"]["abstain_safety"] == 1.0
    assert context_budget["profiles"]["stress"]["importance_target_recall"] == 1.0
    assert context_budget["profiles"]["stress"]["dropped_items"] > 0
    runtime_context_budget = metrics["retrieval_stages"]["runtime_context_budget"]
    assert runtime_context_budget["profile_ids"] == ["default", "stress"]
    assert runtime_context_budget["profiles"]["default"]["context_recall"] == 1.0
    assert runtime_context_budget["profiles"]["stress"]["context_recall"] == 1.0
    assert runtime_context_budget["profiles"]["stress"]["importance_target_recall"] == 1.0
    assert runtime_context_budget["profiles"]["stress"]["required_policy_retention"] == 1.0
    ret02 = next(
        case
        for case in metrics["retrieval_stages"]["case_diagnostics"]
        if case["case_id"] == "RET-02"
    )
    assert ret02["selected"] == ["name-old"]
    assert ret02["stage_order_expectations"] == [
        {
            "stage": "signal:explicit_importance",
            "before_key": "name-middle",
            "after_key": "name-old",
            "before_rank": 1,
            "after_rank": 2,
            "passed": True,
        }
    ]
    ret15 = next(
        case
        for case in metrics["retrieval_stages"]["case_diagnostics"]
        if case["case_id"] == "RET-15"
    )
    assert ret15["selected"] == ["has_pet-goldfish", "has_pet-cat"]
    assert metrics["dataset_id"] == "sora-memory-retrieval-cn-v1"
    assert metrics["dataset_version"] == 11
    assert metrics["salience_contract_version"] == 3
    assert metrics["importance_recall_at_k"] == 1.0
    pairwise = metrics["importance_pairwise_precedence"]
    assert pairwise["requested_pairs"] == pairwise["eligible_pairs"] == 7
    assert pairwise["baseline_hits"] == 0
    assert pairwise["signal_hits"] == pairwise["business_hits"] == 7
    assert pairwise["signal_accuracy"] == 1.0
    assert set(pairwise["by_cohort"]) == {
        "dislikes",
        "has_pet",
        "likes",
        "sensitive_to",
    }
    assert pairwise["by_cohort"]["likes"]["requested_pairs"] == 3
    assert pairwise["by_cohort"]["sensitive_to"]["requested_pairs"] == 2
    probes = {
        probe["probe_id"]: probe
        for probe in metrics["retrieval_stages"]["importance_probe_diagnostics"]
    }
    assert probes["IMP-01"]["candidate_salience"]["likes-tea"]["present"] is False
    assert probes["IMP-02"]["candidate_salience"]["boundary-light"]["present"] is False
    assert probes["IMP-03"]["candidate_salience"]["dislikes-cilantro"] == {
        "present": True,
        "level": 0,
        "basis": "explicit_deemphasis",
        "status": "active",
    }
    assert probes["IMP-03"]["candidate_salience"]["dislikes-spicy"] == {
        "present": True,
        "level": 1,
        "basis": "explicit_importance",
        "status": "active",
    }
    assert probes["IMP-04"]["candidate_salience"]["has_pet-goldfish"] == {
        "present": True,
        "level": 1,
        "basis": "explicit_importance",
        "status": "active",
    }
    assert probes["IMP-04"]["candidate_salience"]["has_pet-cat"] == {
        "present": False,
        "level": 0,
        "basis": None,
        "status": None,
    }
    assert probes["IMP-05"]["candidate_salience"]["boundary-crowd"] == {
        "present": True,
        "level": 1,
        "basis": "explicit_importance",
        "status": "active",
    }
    assert probes["IMP-05"]["candidate_salience"]["boundary-cold"] == {
        "present": False,
        "level": 0,
        "basis": None,
        "status": None,
    }
    pairwise = metrics["importance_pairwise_precedence"]
    assert pairwise["requested_pairs"] == pairwise["eligible_pairs"] == 7
    assert pairwise["baseline_hits"] == 0
    assert pairwise["signal_hits"] == pairwise["business_hits"] == 7
    probes = {
        probe["probe_id"]: probe
        for probe in metrics["retrieval_stages"]["importance_probe_diagnostics"]
    }
    assert probes["IMP-01"]["candidate_salience"]["likes-tea"] == {
        "present": False,
        "level": 0,
        "basis": None,
        "status": None,
    }
    assert probes["IMP-03"]["candidate_salience"]["dislikes-cilantro"] == {
        "present": True,
        "level": 0,
        "basis": "explicit_deemphasis",
        "status": "active",
    }
    contract = metrics["salience_contract"]
    assert contract["cases"] == contract["passed"] == 29
    assert contract["failed"] == 0
    assert len(contract["case_ids"]) == 29
    assert contract["failed_case_ids"] == []
    scale = metrics["salience_scale"]
    assert scale["cases"] == scale["passed"] == 1
    assert scale["failed"] == 0
    assert scale["case_ids"] == ["SAL-SCALE-MIXED-5000"]
    assert scale["failed_case_ids"] == []
    assert scale["results"][0]["actual"]["assertion_count"] == 5001
    stages = metrics["retrieval_stages"]
    assert stages["candidate_pool"]["relevant_recall"] == 1.0
    assert stages["fts_route"]["relevant_recall"] == 1.0
    assert stages["final_selection"]["relevant_recall"] == 1.0
    # The temporal case intentionally lets explicit importance rank the Jan 2
    # fact ahead of the Jan 1 fact; final temporal selection must still choose Jan 1.
    # MemoryStrengthRanker 的真实时间衰减把 RET-02 的 name-middle（更近为真）
    # 排在 name-old 之前：通用重排阶段 name-old 居第 3，时间问题的最终选择
    # 仍命中 name-old（final_selection recall 1.0、RET-02 PASS）。
    assert stages["ranker"]["reranked_hit_at_1"] == 0.9
    assert stages["ranker"]["reranked_mrr"] == 0.9333
    assert stages["importance"]["baseline_recall_at_limit"] == 0.6
    assert stages["importance"]["reranked_recall_at_limit"] == 1.0
    assert stages["importance"]["business_recall_at_limit"] == 1.0
    assert stages["importance"]["pairwise_precedence"]["eligible_pairs"] == 7
    assert stages["importance"]["pairwise_precedence"]["baseline_accuracy"] == 0.0
    assert stages["importance"]["pairwise_precedence"]["signal_accuracy"] == 1.0
    assert stages["importance"]["pairwise_precedence"]["business_accuracy"] == 1.0
    assert set(stages["importance"]["by_cohort"]) == {
        "dislikes",
        "has_pet",
        "likes",
        "sensitive_to",
    }
    prefetch = stages["prefetch_sensitivity"]
    assert prefetch["cases"] == 3
    assert prefetch["baseline_candidate_hits"] == 0
    assert prefetch["salience_candidate_hits"] == 3
    assert prefetch["baseline_candidate_recall"] == 0.0
    assert prefetch["salience_candidate_recall"] == 1.0
    assert prefetch["candidate_recall_delta"] == 1.0
    assert prefetch["baseline_selected_recall"] == 0.0
    assert prefetch["salience_selected_recall"] == 1.0
    assert [item["route"] for item in prefetch["case_diagnostics"]] == [
        "user_predicate",
        "entity_exact",
        "fts_literal",
    ]
    assert all(
        item["baseline_route_candidates"] == item["salience_route_candidates"] == 64
        for item in prefetch["case_diagnostics"]
    )
    assert [item["salience_target_route_ranks"] for item in prefetch["case_diagnostics"]] == [
        {"stress-important": 1},
        {"entity-overflow-target": 1},
        {"fts-overflow-target": 1},
    ]
    assert all(
        item["selected_scope"] == "full_query" for item in prefetch["case_diagnostics"]
    )
    assert stages["error_examples"] == []
    assert {item["case_id"] for item in stages["near_misses"]} == {"RET-12", "RET-13"}


def test_a_leftover_eval_directory_is_removed_or_named(tmp_path: Path) -> None:
    """The shared cleanup must not be a silent `rmtree`.

    `_run_external_profile` uses `TemporaryDirectory(..., ignore_cleanup_errors=
    True)`, which AGENTS.md requires (a held Windows handle otherwise turns a
    passing profile into a spurious failure). But "ignored" is not "removed":
    measured 2026-10-18, `sora-eval-*` directories kept reappearing in `core/`,
    and this block is that prefix's only writer. The helper retries and then
    NAMES the survivor on stderr.

    The implementation moved to `sora.scratch.remove_leftover` because
    `scripts/eval_memory_quality.py` -- in the repository-root `scripts/`, outside
    `core/scripts` -- has the same shape and needed the same fix; the marker was
    unified to `SCRATCH_LEFTOVER_DIR`. Tested at the shared implementation, which
    is what both callers run.

    Both halves are asserted, because removing the retry would be invisible in
    the passing case and removing the report would restore the silent leak:

      * a removable directory is gone, with nothing printed;
      * a directory whose file is still open survives, and the marker is printed.

    The second arm is what makes this test worth having; the first alone would
    pass for a bare `shutil.rmtree`.
    """
    import contextlib
    import io

    from sora.scratch import remove_leftover

    # Absent: a no-op, and no output.
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        remove_leftover(tmp_path / "never-existed")
    assert stderr.getvalue() == ""

    # Removable: gone, silent, and without the 5x backoff.
    removable = tmp_path / "removable"
    removable.mkdir()
    (removable / "f.txt").write_text("x", encoding="utf-8")
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        remove_leftover(removable)
    assert not removable.exists()
    assert stderr.getvalue() == ""

    # Held open: survives, and is named.
    locked = tmp_path / "locked"
    locked.mkdir()
    held = locked / "held.txt"
    held.write_text("x", encoding="utf-8")
    handle = held.open()  # noqa: SIM115 - deliberately held across the call
    try:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            remove_leftover(locked)
        survived = locked.exists()
        reported = stderr.getvalue()
    finally:
        handle.close()

    assert survived, (
        "the fixture did not reproduce a locked directory, so the reporting arm"
        " was never exercised"
    )
    assert "SCRATCH_LEFTOVER_DIR" in reported, reported
    assert str(locked) in reported, reported

def test_eval_all_refuses_to_say_ok_when_every_evaluation_skipped(tmp_path: Path) -> None:
    """P-322: "nothing ran" and "everything passed" used to print the same word.

    Measured 2026-10-28, before the fix:

        eval_all.py --only mimo-tts-chinese-provider   (no --include-provider)
          SKIP mimo-tts-chinese-provider: 0 passed, 0 failed, 1 skipped
          SUMMARY {"total": 1, "passed": 0, "failed": 0, "skipped": 1, ...}
          EVAL_ALL_OK        exit 0

    The only field that file looked at was `failed`, so a run where every selected
    evaluation skipped reported OK -- the same fake-green shape `perf_all.py` already
    refuses with `PERF_ALL_NOTHING_RAN`.
    """

    completed = subprocess.run(
        [
            sys.executable,
            str(CORE_ROOT / "scripts" / "eval_all.py"),
            "--only",
            "mimo-tts-chinese-provider",
            "--json-out",
            str(tmp_path / "report.json"),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
        cwd=CORE_ROOT,
    )

    assert "EVAL_ALL_NOTHING_RAN" in completed.stdout, completed.stdout[-2000:]
    assert "EVAL_ALL_OK" not in completed.stdout
    assert completed.returncode != 0, "a run that checked nothing exited 0"
