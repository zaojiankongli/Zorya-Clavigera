"""Shared SQLite fixture/trace plumbing for open retrieval evaluators."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from sqlalchemy import text

from sora.cognition.retrieval_eval import CandidateStageTrace
from sora.cognition.salience import ImportanceBasis, ImportanceLevel, ImportanceSignal
from sora.cognition.store import CognitionStore
from sora.evaluation_data import OpenMemoryRetrievalDataset


async def seed_open_dataset(
    cognition: CognitionStore,
    dataset: OpenMemoryRetrievalDataset,
) -> tuple[dict[str, str], dict[str, str]]:
    """Seed only typed fixture facts and return key/id plus predicate maps."""

    key_to_id: dict[str, str] = {}
    fact_predicates = {fact.key: fact.predicate for fact in dataset.facts}
    for fact in dataset.facts:
        evidence_id = await cognition.append_evidence(
            content=fact.evidence,
            source="eval_open_retrieval",
            occurred_at=fact.occurred_at,
        )
        importance = None
        if fact.salience_level is not None:
            importance = ImportanceSignal(
                level=ImportanceLevel(fact.salience_level),
                basis=ImportanceBasis(fact.salience_basis or ""),
            )
        assertion = await cognition.upsert_assertion(
            subject=fact.subject,
            predicate=fact.predicate,
            object=fact.object,
            source_evidence_id=evidence_id,
            importance=importance,
        )
        if assertion is None:
            raise RuntimeError(f"open fixture fact rejected: {fact.key}")
        key_to_id[fact.key] = assertion.id
    return key_to_id, fact_predicates


async def load_open_trace_candidates(
    engine: Any,
    trace_id: str | None,
    *,
    id_to_key: Mapping[str, str],
) -> tuple[CandidateStageTrace, ...]:
    """Load and validate content-free candidate trace rows."""

    if trace_id is None:
        return ()
    async with engine.connect() as conn:
        raw = await conn.execute(
            text(
                "SELECT candidates_json FROM memory_retrieval_traces "
                "WHERE id = :id"
            ),
            {"id": trace_id},
        )
        payload = raw.scalar_one_or_none()
    if payload is None:
        return ()

    candidates: list[CandidateStageTrace] = []
    for row in json.loads(str(payload)):
        if not isinstance(row, dict):
            continue
        key = id_to_key.get(str(row.get("id")))
        stages = row.get("stage_ranks")
        salience = row.get("salience")
        if (
            key is None
            or not isinstance(stages, dict)
            or not isinstance(stages.get("routes"), dict)
            or not isinstance(stages.get("signals"), dict)
            or not isinstance(salience, dict)
        ):
            continue
        candidates.append(
            CandidateStageTrace(
                key=key,
                route_ranks={
                    str(route): int(rank)
                    for route, rank in stages["routes"].items()
                },
                eligible=bool(row.get("eligible")),
                filter_reason=(
                    str(row["filter_reason"])
                    if row.get("filter_reason") is not None
                    else None
                ),
                baseline_rank=int(stages["baseline"]),
                reranked_rank=int(stages["reranked"]),
                selected_rank=(
                    int(stages["selected"])
                    if stages.get("selected") is not None
                    else None
                ),
                signal_ranks={
                    str(name): int(rank)
                    for name, rank in stages["signals"].items()
                },
                salience_present=bool(salience.get("present")),
                salience_level=int(salience.get("level", 0)),
                salience_basis=(
                    str(salience["basis"])
                    if salience.get("basis") is not None
                    else None
                ),
                salience_status=(
                    str(salience["status"])
                    if salience.get("status") is not None
                    else None
                ),
            )
        )
    return tuple(candidates)

