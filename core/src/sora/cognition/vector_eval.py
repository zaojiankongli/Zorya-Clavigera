"""Offline structural evaluation for bounded vector reranking.

This evaluator uses deterministic vectors and a temporary SQLite database. It
does not claim embedding semantic quality and never contacts a Provider. The
dataset focuses on the architecture boundary that must remain true when more
rerankers are added: vector ranking can reorder a bounded primary window, but
cannot expand it; explicit salience remains a business tie-break after fused
relevance.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any


def load_vector_rerank_dataset(dataset_path: Path) -> dict[str, Any]:
    raw = json.loads(dataset_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("vector rerank dataset must be an object")
    if raw.get("dataset_id") != "sora-vector-rerank-scope-cn-v1":
        raise ValueError("unsupported vector rerank dataset")
    if raw.get("version") != 1:
        raise ValueError("unsupported vector rerank dataset version")
    cases = raw.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("vector rerank dataset cases must be non-empty")
    ids: set[str] = set()
    allowed = {"scope_exclusion", "within_window_rerank", "salience_tiebreak"}
    for case in cases:
        if not isinstance(case, dict):
            raise ValueError("vector rerank cases must be objects")
        case_id = case.get("id")
        if not isinstance(case_id, str) or not case_id or case_id in ids:
            raise ValueError("vector rerank case ids must be unique and non-empty")
        ids.add(case_id)
        if case.get("kind") not in allowed:
            raise ValueError(f"unsupported vector rerank case kind: {case.get('kind')!r}")
        if (
            type(case.get("candidate_count")) is not int
            or case["candidate_count"] < 2
            or type(case.get("target_index")) is not int
            or not 0 <= case["target_index"] < case["candidate_count"]
        ):
            raise ValueError(f"invalid candidate bounds for {case_id}")
        if not isinstance(case.get("expected"), str) or not case["expected"]:
            raise ValueError(f"missing expected label for {case_id}")
        predicate = case.get("predicate", "likes")
        query = case.get("query", "我喜欢什么")
        if not isinstance(predicate, str) or not predicate:
            raise ValueError(f"invalid predicate for {case_id}")
        if not isinstance(query, str) or not query:
            raise ValueError(f"invalid query for {case_id}")
    kinds = {str(case["kind"]) for case in cases}
    if not {"scope_exclusion", "within_window_rerank", "salience_tiebreak"} <= kinds:
        raise ValueError("vector rerank dataset must cover all registered case kinds")
    return raw


async def _run_vector_case(case: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    from sqlalchemy import text

    from sora.cognition.indexing import EmbeddingIndexStore, pack_f32
    from sora.cognition.ranking import DEFAULT_RANKING_SIGNALS, fuse_ranked_assertions
    from sora.cognition.store import Assertion, CognitionStore
    from sora.config import PROVIDER_STATUS
    from sora.store import apply_migrations, create_engine, dispose_engine

    kind = str(case["kind"])
    if kind == "salience_tiebreak":
        def assertion(identifier: str, importance_level: int) -> Assertion:
            return Assertion(
                id=identifier,
                subject="user",
                predicate="likes",
                object=identifier,
                confidence=0.5,
                status="active",
                source_evidence_id=f"evidence-{identifier}",
                created_at="2026-01-01T00:00:00+00:00",
                updated_at="2026-01-01T00:00:00+00:00",
                importance_level=importance_level,
            )

        important = assertion("important", 1)
        routine = assertion("routine", 0)
        ranked = fuse_ranked_assertions(
            [routine, important],
            [important, routine],
            ranking_signals=DEFAULT_RANKING_SIGNALS,
        )
        passed = ranked[0].id == "important"
        return passed, {
            "selected": [item.id for item in ranked],
            "expected": "important_first",
        }

    with tempfile.TemporaryDirectory(
        prefix="sora-vector-rerank-", ignore_cleanup_errors=True
    ) as raw:
        engine = await create_engine(Path(raw) / "state.db")
        try:
            await apply_migrations(engine)
            cognition = CognitionStore(engine)
            index = EmbeddingIndexStore(engine, cognition=cognition)
            await index.ensure_space()
            assertion_ids: list[str] = []
            cache_rows: list[dict[str, object]] = []
            target_index = int(case["target_index"])
            predicate = str(case.get("predicate", "likes"))
            query = str(case.get("query", "我喜欢什么"))
            object_prefix = str(case.get("object_prefix", "偏好"))
            for index_value in range(int(case["candidate_count"])):
                evidence = await cognition.append_evidence(
                    content=f"vector rerank fixture {object_prefix}{index_value}",
                    source="eval_vector_rerank",
                )
                assertion = await cognition.upsert_assertion(
                    subject="user",
                    predicate=predicate,
                    object=f"{object_prefix}{index_value}",
                    source_evidence_id=evidence,
                )
                if assertion is None:
                    raise RuntimeError(f"fixture assertion rejected: {index_value}")
                assertion_ids.append(assertion.id)
                vector = [1.0, 0.0] if index_value == target_index else [0.0, 1.0]
                cache_rows.append(
                    {
                        "cache_id": f"cache-{index_value}",
                        "space_id": "assertions-v1",
                        "generation": 1,
                        "target_type": "assertion",
                        "target_id": assertion.id,
                        "vector": pack_f32(vector),
                        # The revision the assertion actually sits at. A seeded 0
                        # would now be refused by the read gate (source_revision
                        # must equal a.revision), so the eval would measure its
                        # own staleness policy instead of rerank quality.
                        "source_revision": int(getattr(assertion, "revision", 0)),
                        "updated_at": "2026-01-01T00:00:00+00:00",
                    }
                )
            async with engine.begin() as conn:
                await conn.execute(
                    text(
                        """
                        INSERT INTO embedding_cache
                            (cache_id, space_id, generation, target_type, target_id,
                             vector, source_revision, updated_at)
                        VALUES (:cache_id, :space_id, :generation, :target_type, :target_id,
                                :vector, :source_revision, :updated_at)
                        """
                    ),
                    cache_rows,
                )
            PROVIDER_STATUS["embedding"] = "configured"
            try:
                hits = await index.vector_candidate_hits(
                    query,
                    allowed_ids=assertion_ids,
                    limit=len(assertion_ids),
                    query_vector=[1.0, 0.0],
                )
            finally:
                PROVIDER_STATUS["embedding"] = "disabled"
            hit_ids = [hit.id for hit in hits]
            target_id = assertion_ids[target_index]
            if kind == "scope_exclusion":
                passed = target_id not in hit_ids and len(hit_ids) == 5
                expected = "excluded"
            else:
                passed = bool(hit_ids) and hit_ids[0] == target_id and len(hit_ids) == 5
                expected = "rank_1"
            return passed, {
                "candidate_count": len(assertion_ids),
                "returned_count": len(hit_ids),
                "target_in_window": target_id in hit_ids,
                "target_rank": hit_ids.index(target_id) + 1 if target_id in hit_ids else None,
                "expected": expected,
            }
        finally:
            await dispose_engine(engine)


async def run_vector_rerank_evaluation(dataset_path: Path) -> dict[str, Any]:
    """Run the deterministic vector-rerank fixture and return traceable metrics."""

    dataset = load_vector_rerank_dataset(dataset_path)
    results: list[dict[str, Any]] = []
    for case in dataset["cases"]:
        passed, actual = await _run_vector_case(case)
        result = {
            "id": case["id"],
            "name": case["name"],
            "passed": passed,
            "actual": actual,
        }
        results.append(result)

    failed_ids = [str(item["id"]) for item in results if not item["passed"]]
    total = len(results)
    def inventory(kinds: set[str]) -> dict[str, Any]:
        indexes = [
            index
            for index, case in enumerate(dataset["cases"])
            if str(case["kind"]) in kinds
        ]
        passed = sum(bool(results[index]["passed"]) for index in indexes)
        return {
            "cases": len(indexes),
            "passed": passed,
            "failed": len(indexes) - passed,
            "case_ids": [str(dataset["cases"][index]["id"]) for index in indexes],
            "failed_case_ids": [
                str(results[index]["id"])
                for index in indexes
                if not results[index]["passed"]
            ],
        }

    metrics = {
        "dataset_id": dataset["dataset_id"],
        "dataset_version": dataset["version"],
        "dataset_case_count": total,
        "cases": total,
        "passed": total - len(failed_ids),
        "failed": len(failed_ids),
        "accuracy": round((total - len(failed_ids)) / total, 4),
        "case_ids": [str(item["id"]) for item in results],
        "failed_case_ids": failed_ids,
        "candidate_scope": inventory({"scope_exclusion", "within_window_rerank"}),
        "vector_rerank": inventory({"within_window_rerank"}),
        "salience_precedence": inventory({"salience_tiebreak"}),
    }
    for summary in (
        metrics["candidate_scope"],
        metrics["vector_rerank"],
        metrics["salience_precedence"],
    ):
        summary["accuracy"] = round(summary["passed"] / max(1, summary["cases"]), 4)
    by_predicate: dict[str, dict[str, Any]] = {}
    for predicate in sorted(
        {str(case.get("predicate", "likes")) for case in dataset["cases"]}
    ):
        indexes = [
            index
            for index, case in enumerate(dataset["cases"])
            if str(case.get("predicate", "likes")) == predicate
        ]
        passed = sum(bool(results[index]["passed"]) for index in indexes)
        by_predicate[predicate] = {
            "cases": len(indexes),
            "passed": passed,
            "failed": len(indexes) - passed,
            "accuracy": round(passed / max(1, len(indexes)), 4),
            "case_ids": [str(dataset["cases"][index]["id"]) for index in indexes],
            "failed_case_ids": [
                str(results[index]["id"])
                for index in indexes
                if not results[index]["passed"]
            ],
        }
    metrics["by_predicate"] = by_predicate
    return {"dataset": dataset, "results": results, "metrics": metrics}
