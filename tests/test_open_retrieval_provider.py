from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from sora.cognition.open_retrieval_provider import build_open_embedding_plan
from sora.cognition.retrieval import PREDICATE_PROTOTYPES, query_needs_semantic_rewrite
from sora.evaluation_data import load_open_memory_retrieval_dataset
from sora.ports.embedding import EMBED_BATCH_SIZE

REPO_ROOT = Path(__file__).resolve().parents[1]
DATASET_PATH = REPO_ROOT / "evals" / "memory_retrieval_open_cn_v1.json"

# Natural questions with no declared predicate anywhere in them. They exist only to
# make a dataset whose embedding plan needs a second batch; none of them is a case in
# the checked-in held-out set.
_REWRITE_QUERY_TEMPLATES = (
    "她那天顺口提到的第{n}件事后来怎么处理的",
    "编号{n}那次她是怎么应对的",
    "第{n}回她那件事最后落到哪儿了",
    "她之前说过的那个{n}号安排是什么情况",
    "关于{n}她当时是怎么答复的",
)


def _rewrite_needing_queries(count: int) -> list[str]:
    queries = [
        template.format(n=n)
        for n in range(1, 9)
        for template in _REWRITE_QUERY_TEMPLATES
    ][:count]
    assert len(queries) == count, "fixture ran out of distinct paraphrases"
    # Self-check: these only widen the plan while the lexical parse still misses them.
    # If an interpreter ever learns them, the budget-refusal path below would stop
    # being exercised and this assert is what turns that into a loud failure.
    assert all(query_needs_semantic_rewrite(query) for query in queries)
    return queries


def _write_over_budget_dataset(tmp_path: Path) -> Path:
    """A valid dataset whose plan needs two embedding batches, so a budget of 1 refuses."""

    prototype_text_count = sum(
        len(prototype.embed_texts) for prototype in PREDICATE_PROTOTYPES
    )
    # Past one batch by exactly one input when the prototypes alone do not already
    # cross the batch edge; at least one case, because the parser refuses empty ones.
    needed_queries = max(1, EMBED_BATCH_SIZE + 1 - prototype_text_count)
    queries = _rewrite_needing_queries(needed_queries)
    payload = {
        "dataset_id": "sora-memory-retrieval-open-cn-v1",
        "version": 1,
        "description": "synthetic fixture: one case past a single embedding batch",
        "facts": [
            {
                "key": "fixture-fact",
                "subject": "user",
                "predicate": "likes",
                "object": "咖啡",
                "evidence": "fixture",
                "occurred_at": "2026-01-01T00:00:00+00:00",
            }
        ],
        "cases": [
            {
                "id": f"FIXTURE-{index:03d}",
                "query": query,
                "cohort": "unanswerable_unknown",
                "time_scope": "any",
                "answerability": "abstain",
                "abstain_reason": "fixture: no recorded fact answers this",
            }
            for index, query in enumerate(queries, 1)
        ],
    }
    path = tmp_path / "over-budget-dataset.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    plan = build_open_embedding_plan(load_open_memory_retrieval_dataset(path))
    assert plan.request_upper_bound == 2
    return path


def _run_script(*argv: str, max_requests: int = 1) -> subprocess.CompletedProcess[str]:
    core_root = REPO_ROOT / "core"
    script = core_root / "scripts" / "eval_open_embedding_retrieval.py"
    environment = os.environ.copy()
    environment["SORA_EVAL_MAX_PROVIDER_REQUESTS"] = str(max_requests)
    return subprocess.run(
        [sys.executable, str(script), *argv],
        cwd=core_root,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )


@pytest.mark.parametrize("duplicate_exemplars", [False, True])
def test_open_embedding_plan_is_bounded_and_provider_free(monkeypatch, duplicate_exemplars) -> None:
    import socket
    from dataclasses import replace

    from sora.cognition import open_retrieval_provider as planning

    def fail_network(*_args, **_kwargs):
        pytest.fail("request planning attempted network access")

    monkeypatch.setattr(socket.socket, "connect", fail_network)
    monkeypatch.setattr(socket, "getaddrinfo", fail_network)
    prototypes = PREDICATE_PROTOTYPES
    if duplicate_exemplars:
        prototypes = tuple(
            replace(item, exemplars=(*item.exemplars, item.canonical_query, *item.exemplars))
            for item in prototypes
        )
        monkeypatch.setattr(planning, "PREDICATE_PROTOTYPES", prototypes)
    assert {"routine", "origin", "skill"} <= {item.predicate for item in prototypes}
    # Raw declarations give an independent uniqueness oracle; repeated exemplars
    # must not increase the billable input count or eat the one-request budget.
    prototype_texts = [
        text for item in prototypes for text in {item.canonical_query, *item.exemplars}
    ]
    assert len(prototype_texts) == len(set(prototype_texts))
    dataset = load_open_memory_retrieval_dataset(DATASET_PATH)
    semantic_cases = [case for case in dataset.cases if query_needs_semantic_rewrite(case.query)]
    assert {case.id for case in semantic_cases} == {
        "OPEN-C01", "OPEN-C05", "OPEN-O01", "OPEN-O02",
    }
    inputs = [case.query for case in semantic_cases] + prototype_texts
    assert len(inputs) == len(set(inputs))
    plan = build_open_embedding_plan(dataset)

    assert plan.dataset_id == "sora-memory-retrieval-open-cn-v1"
    assert plan.dataset_case_count == 36
    # Offline interpretation now resolves 32 of the 36 paraphrases lexically, so only
    # 4 still ask a Provider to embed them. Prototype texts are dataset-independent;
    # since possession/team joined the declared vocabulary the prototype texts alone
    # outgrow one batch, so the plan is a faithful multi-batch partition.
    assert plan.semantic_query_count == 4
    assert plan.prototype_text_count == len(prototype_texts)
    assert plan.embedding_inputs == len(inputs)
    assert plan.embedding_batch_size == EMBED_BATCH_SIZE == 32
    assert len(plan.embedding_batches) == -(-len(inputs) // EMBED_BATCH_SIZE)
    assert sum(plan.embedding_batches) == plan.embedding_inputs
    assert all(1 <= size <= EMBED_BATCH_SIZE for size in plan.embedding_batches)
    assert plan.request_upper_bound == len(plan.embedding_batches)
    # Planning must be serializable without carrying a key, endpoint, or query text.
    serialized = json.dumps(plan.as_dict(), ensure_ascii=False)
    assert "api_key" not in serialized
    assert "https://" not in serialized
    assert "她" not in serialized


def test_open_embedding_script_runs_inside_an_expressible_budget() -> None:
    """The checked-in dataset dry-runs inside an expressible budget.

    Since possession/team joined the prototype vocabulary the plan needs two
    embedding batches, so the smallest budget that fits is 2 — one batch per
    request upper bound.
    """

    result = _run_script("--dry-run", max_requests=2)

    assert result.returncode == 0
    assert "OPEN_EMBED_PROVIDER_DRY_RUN" in result.stdout
    assert "PROVIDER_BUDGET_FAIL" not in result.stdout
    plan_line = next(
        line for line in result.stdout.splitlines() if line.startswith("OPEN_EMBED_PLAN ")
    )
    assert json.loads(plan_line.removeprefix("OPEN_EMBED_PLAN "))["request_upper_bound"] == 2


def test_open_embedding_script_honors_runner_budget_before_network(tmp_path: Path) -> None:
    """Refusal must still fire: a plan above the budget exits 2 before any dry-run work."""

    dataset = _write_over_budget_dataset(tmp_path)
    result = _run_script("--dataset", str(dataset), "--dry-run")

    assert result.returncode == 2
    assert "PROVIDER_BUDGET_FAIL" in result.stdout
    assert "request_upper_bound=2" in result.stdout
    assert "max_requests=1" in result.stdout
    assert "OPEN_EMBED_PROVIDER_DRY_RUN" not in result.stdout


def test_over_budget_fixture_is_rejected_by_a_zero_budget(tmp_path: Path) -> None:
    """A budget below 1 is a usage error, not a refusal — pin both edges of the gate."""

    core_root = REPO_ROOT / "core"
    script = core_root / "scripts" / "eval_open_embedding_retrieval.py"
    result = subprocess.run(
        [sys.executable, str(script), "--dry-run", "--max-requests", "0"],
        cwd=core_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )

    assert result.returncode == 2
    assert "must be positive" in result.stderr
    assert "PROVIDER_BUDGET_FAIL" not in result.stdout
