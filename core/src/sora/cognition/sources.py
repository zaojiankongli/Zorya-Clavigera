"""Typed source references and existence validation (C1 11.2).

A source reference is ``<kind>:<target-id>``. Kinds map to owner tables whose
primary key is either ``id`` or a named key column. Validation is fail-closed:
an unknown kind, a missing row or a tombstoned target rejects the whole batch,
so proposals can never build on evidence that has been forgotten or never
existed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

# kind -> (table, primary-key column)
_KIND_TABLES: dict[str, tuple[str, str]] = {
    "evidence": ("evidence_events", "id"),
    "assertion": ("assertions", "id"),
    "episode": ("episodes", "id"),
    "reflection": ("reflections", "reflection_id"),
    "shared_project": ("shared_projects", "project_id"),
    "project_artifact": ("project_artifacts", "artifact_id"),
    "project_contribution": ("project_contributions", "id"),
    "project_question": ("project_questions", "id"),
    "project_decision": ("project_decisions", "decision_id"),
    "project_next_step": ("project_next_steps", "next_step_id"),
    "initiative": ("initiative_candidates", "candidate_id"),
}


class SourceValidationError(ValueError):
    """One or more source references failed existence/type/tombstone checks."""


@dataclass(frozen=True, slots=True)
class SourceRef:
    kind: str
    target_id: str

    @classmethod
    def parse(cls, ref: str) -> SourceRef:
        kind, sep, target = ref.partition(":")
        if not sep or not kind or not target or kind not in _KIND_TABLES:
            raise SourceValidationError(f"invalid source reference: {ref!r}")
        return cls(kind=kind, target_id=target)

    def __str__(self) -> str:
        return f"{self.kind}:{self.target_id}"


def parse_refs(refs: list[str]) -> list[SourceRef]:
    return [SourceRef.parse(ref) for ref in refs]


async def validate_refs(conn: AsyncConnection, refs: list[str]) -> list[SourceRef]:
    """Fail-closed existence + tombstone validation for a batch of references.

    Returns the parsed refs when every one exists and is not tombstoned;
    raises :class:`SourceValidationError` otherwise. The batch is atomic from
    the caller's perspective: either every reference is usable or none are.
    Existence and tombstone checks share one SQL statement for the full batch.
    """
    parsed = parse_refs(refs)
    if not parsed:
        return parsed
    table_expr = " UNION ALL ".join(
        f"SELECT :k{i} AS kind, :id{i} AS target, "
        f"EXISTS(SELECT 1 FROM {table} WHERE {pk} = :id{i}) AS found, "
        f"EXISTS(SELECT 1 FROM memory_tombstones WHERE target_id = :id{i}) "
        "AS tombstoned"
        for i, p in enumerate(parsed)
        for table, pk in (_KIND_TABLES[p.kind],)
    )
    params: dict[str, Any] = {}
    for i, p in enumerate(parsed):
        params[f"k{i}"] = p.kind
        params[f"id{i}"] = p.target_id
    rows = (
        await conn.execute(text(table_expr), params)
    ).mappings().all()
    missing = [
        (row["kind"], row["target"])
        for row in rows
        if not row["found"]
    ]
    if missing:
        raise SourceValidationError(
            "missing source refs: " + ", ".join(f"{k}:{t}" for k, t in missing)
        )
    blocked = {str(row["target"]) for row in rows if row["tombstoned"]}
    if blocked:
        raise SourceValidationError(
            "tombstoned source refs: " + ", ".join(sorted(blocked))
        )
    return parsed
