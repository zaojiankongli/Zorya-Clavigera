"""Opt-in Provider-backed semantic profile for held-out open retrieval.

The command is intentionally separate from the offline lexical baseline:

    uv run python scripts/eval_open_embedding_retrieval.py --dry-run --max-requests 4
    uv run python scripts/eval_open_embedding_retrieval.py --max-requests 4

The second form contacts the explicitly configured embedding Provider.  It
never contacts a Provider when configuration is incomplete, and it always
checks the conservative request upper bound before creating a client.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from sora.scratch import pin_scratch_root_or_force

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from sora.cognition.open_retrieval_eval import (  # noqa: E402
    OpenRetrievalResult,
    evaluate_open_case,
    summarize_open_retrieval,
)
from sora.cognition.open_retrieval_provider import build_open_embedding_plan  # noqa: E402
from sora.cognition.open_retrieval_runner import (  # noqa: E402
    load_open_trace_candidates,
    seed_open_dataset,
)
from sora.cognition.query_intent import QueryIntent  # noqa: E402
from sora.cognition.retrieval import (  # noqa: E402
    PREDICATE_PROTOTYPES,
    PROTOTYPE_REWRITE_MARGIN,
    PROTOTYPE_REWRITE_MIN_COSINE,
    align_prototype_with_query,
    match_query_prototype_diagnostic,
    query_needs_semantic_rewrite,
    rank_query_prototypes,
)
from sora.cognition.store import CognitionStore  # noqa: E402
from sora.evaluation_data import load_open_memory_retrieval_dataset  # noqa: E402
from sora.ports.embedding import build_embedding, embedding_settings_from_env  # noqa: E402
from sora.store import apply_migrations, create_engine, dispose_engine  # noqa: E402
from sora.vector_math import finite_embedding_vector  # noqa: E402

DATASET_PATH = REPO_ROOT / "evals" / "memory_retrieval_open_cn_v1.json"


def _redacted_profile(base_url: str) -> str:
    host = urlsplit(base_url).hostname or "unlabeled"
    return re.sub(r"[^A-Za-z0-9_.:-]", "_", host)[:80] or "unlabeled"


def _score_bucket(value: float | None) -> str:
    if value is None:
        return "none"
    if value < 0.5:
        return "low"
    if value < 0.65:
        return "medium"
    if value < 0.8:
        return "high"
    return "very_high"


async def _run_provider(
    dataset_path: Path,
) -> tuple[dict[str, object], tuple[OpenRetrievalResult, ...]] | None:
    pin_scratch_root_or_force()
    settings = embedding_settings_from_env()
    if settings is None:
        return None
    dataset = load_open_memory_retrieval_dataset(dataset_path)
    plan = build_open_embedding_plan(dataset)
    client = build_embedding()
    try:
        semantic_queries = [
            case.query
            for case in dataset.cases
            if query_needs_semantic_rewrite(case.query)
        ]
        prototype_texts = [
            text
            for prototype in PREDICATE_PROTOTYPES
            for text in prototype.embed_texts
        ]
        inputs = [*semantic_queries, *prototype_texts]
        vectors = await client.embed_many(inputs)
        query_vectors = dict(
            zip(semantic_queries, vectors[: len(semantic_queries)], strict=True)
        )
        cursor = len(semantic_queries)
        prototype_vectors: dict[str, list[list[float]]] = {}
        for prototype in PREDICATE_PROTOTYPES:
            values = vectors[cursor : cursor + len(prototype.embed_texts)]
            cursor += len(prototype.embed_texts)
            valid = [
                vector
                for vector in (finite_embedding_vector(item) for item in values)
                if vector is not None
            ]
            if valid:
                prototype_vectors[prototype.id] = valid

        with tempfile.TemporaryDirectory(
            prefix="sora-open-retrieval-provider-", ignore_cleanup_errors=True
        ) as raw_directory:
            engine = await create_engine(Path(raw_directory) / "open-retrieval.db")
            await apply_migrations(engine)
            cognition = CognitionStore(engine)
            key_to_id, fact_predicates = await seed_open_dataset(cognition, dataset)
            id_to_key = {value: key for key, value in key_to_id.items()}
            results = []
            rewrite_profiles: dict[str, str | None] = {}
            rewrite_diagnostics: dict[str, dict[str, object]] = {}
            try:
                for case in dataset.cases:
                    interpreted_as: str | None = None
                    intent: QueryIntent | None = None
                    if query_needs_semantic_rewrite(case.query):
                        vector = query_vectors.get(case.query)
                        vector = finite_embedding_vector(vector)
                        ranked = (
                            rank_query_prototypes(
                                vector,
                                prototype_vectors,
                                query=case.query,
                            )
                            if vector is not None
                            else ()
                        )
                        match = (
                            match_query_prototype_diagnostic(
                                vector,
                                prototype_vectors,
                                query=case.query,
                            )
                            if vector is not None
                            else None
                        )
                        prototype = match.prototype if match is not None else None
                        aligned = (
                            align_prototype_with_query(case.query, prototype)
                            if prototype is not None
                            else None
                        )
                        intent = (
                            QueryIntent.from_prototype(case.query, aligned)
                            if aligned is not None
                            else None
                        )
                        interpreted_as = (
                            intent.retrieval_query() if intent is not None else None
                        )
                        rewrite_profiles[case.id] = (
                            intent.profile_id if intent is not None else None
                        )
                        best_score = ranked[0].score if ranked else None
                        best_margin = (
                            ranked[0].score - ranked[1].score
                            if len(ranked) > 1
                            else None
                        )
                        if vector is None:
                            reject_reason = "no_query_vector"
                        elif not ranked:
                            reject_reason = "no_focus_candidate"
                        elif best_score < PROTOTYPE_REWRITE_MIN_COSINE:
                            reject_reason = "below_min_cosine"
                        elif (
                            best_margin is not None
                            and best_margin < PROTOTYPE_REWRITE_MARGIN
                        ):
                            reject_reason = "ambiguous_margin"
                        else:
                            reject_reason = "accepted"
                        rewrite_diagnostics[case.id] = {
                            "accepted": match is not None,
                            "reject_reason": reject_reason,
                            "score_bucket": _score_bucket(best_score),
                            "margin_bucket": _score_bucket(best_margin),
                            "candidate_count": len(ranked),
                        }
                    else:
                        rewrite_profiles[case.id] = None
                    selected, trace_id = await cognition.search_active_with_trace(
                        case.query,
                        limit=5,
                        interpreted_as=interpreted_as,
                        object_hint=(
                            intent.object_hint
                            if intent is not None
                            and intent.answerability == "candidate"
                            else None
                        ),
                        object_scope=(
                            intent.object_scope
                            if intent is not None
                            and intent.answerability == "candidate"
                            else None
                        ),
                    )
                    candidates = await load_open_trace_candidates(
                        engine,
                        trace_id,
                        id_to_key=id_to_key,
                    )
                    selected_keys = tuple(
                        id_to_key[item.id]
                        for item in selected
                        if item.id in id_to_key
                    )
                    results.append(
                        evaluate_open_case(
                            case,
                            candidates=candidates,
                            selected_keys=selected_keys,
                            fact_predicates=fact_predicates,
                            trace_present=trace_id is not None,
                        )
                    )
            finally:
                await dispose_engine(engine)
    finally:
        await client.aclose()

    metrics = summarize_open_retrieval(
        results,
        dataset_id=dataset.dataset_id,
        dataset_version=dataset.version,
        dataset_case_count=dataset.case_count,
    )
    metrics.update(
        {
            "retrieval_profile": "provider-semantic-prototype",
            "provider": "configured",
            "provider_profile": _redacted_profile(settings["base_url"]),
            "embedding_model": settings["model"],
            "embedding_dim": next(
                (
                    len(vector)
                    for vector in vectors
                    if vector is not None
                ),
                None,
            ),
            "semantic_rewrite_cases": len(semantic_queries),
            "rewrite_profiles": {
                case_id: profile
                for case_id, profile in sorted(rewrite_profiles.items())
                if profile is not None
            },
            "rewrite_diagnostics": rewrite_diagnostics,
            "embedding_inputs": plan.embedding_inputs,
            "embedding_batches": list(plan.embedding_batches),
            "request_upper_bound": plan.request_upper_bound,
            "requests_total": plan.request_upper_bound,
            "embedding_requests": plan.request_upper_bound,
            "failed_requests": 0,
        }
    )
    return metrics, tuple(results)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Opt-in open retrieval embedding evaluation")
    parser.add_argument("--dataset", type=Path, default=DATASET_PATH)
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the request plan without contacting a Provider",
    )
    parser.add_argument("--max-requests", type=int, default=None)
    args = parser.parse_args(argv)
    if args.max_requests is not None and args.max_requests < 1:
        parser.error("--max-requests must be positive")
    if args.max_requests is None:
        configured_limit = os.environ.get("SORA_EVAL_MAX_PROVIDER_REQUESTS")
        if configured_limit:
            try:
                args.max_requests = int(configured_limit)
            except ValueError:
                parser.error("SORA_EVAL_MAX_PROVIDER_REQUESTS must be an integer")
            if args.max_requests < 1:
                parser.error("SORA_EVAL_MAX_PROVIDER_REQUESTS must be positive")

    dataset = load_open_memory_retrieval_dataset(args.dataset)
    plan = build_open_embedding_plan(dataset)
    print("OPEN_EMBED_PLAN " + json.dumps(plan.as_dict(), ensure_ascii=False, sort_keys=True))
    if args.max_requests is not None and plan.request_upper_bound > args.max_requests:
        print(
            "PROVIDER_BUDGET_FAIL "
            f"request_upper_bound={plan.request_upper_bound} "
            f"max_requests={args.max_requests}"
        )
        return 2
    if args.dry_run:
        print("OPEN_EMBED_PROVIDER_DRY_RUN")
        return 0
    if embedding_settings_from_env() is None:
        print("OPEN_EMBED_PROVIDER_SKIPPED reason=unconfigured")
        return 0

    provider_result = asyncio.run(_run_provider(args.dataset))
    if provider_result is None:
        print("OPEN_EMBED_PROVIDER_SKIPPED reason=unconfigured")
        return 0
    metrics, results = provider_result
    for result in results:
        detail = f"cohort={result.cohort}"
        if result.failed_stages:
            detail += f" stages={','.join(result.failed_stages)}"
        print(f"{'PASS' if result.passed else 'FAIL'} {result.case_id} {detail}")
    print(
        "OPEN_EMBED_METRICS "
        + json.dumps(metrics, ensure_ascii=False, sort_keys=True)
    )
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(metrics, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print("OPEN_EMBED_RETRIEVAL_OK" if metrics["accepted"] else "OPEN_EMBED_RETRIEVAL_NOT_ACCEPTED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
