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

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncConnection

# kind -> (table, primary-key column)
_KIND_TABLES: dict[str, tuple[str, str]] = {
    "evidence": ("evidence_events", "id"),
    "assertion": ("assertions", "id"),
    "episode": ("episodes", "id"),
    "reflection": ("reflections", "reflection_id"),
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
    """
    parsed = parse_refs(refs)
    if not parsed:
        return parsed
    table_expr = " UNION ALL ".join(
        f"SELECT :k{i} AS kind, :id{i} AS target FROM {table} WHERE {pk} = :id{i}"
        for i, (kind, (table, pk)) in enumerate(
            (p.kind, _KIND_TABLES[p.kind]) for p in parsed
        )
    )
    params: dict[str, Any] = {}
    for i, p in enumerate(parsed):
        params[f"k{i}"] = p.kind
        params[f"id{i}"] = p.target_id
    rows = (
        await conn.execute(text(f"SELECT kind, target FROM ({table_expr})"), params)
    ).mappings()
    found = {(row["kind"], row["target"]) for row in rows}
    missing = [(p.kind, p.target_id) for p in parsed if (p.kind, p.target_id) not in found]
    if missing:
        raise SourceValidationError(
            "missing source refs: " + ", ".join(f"{k}:{t}" for k, t in missing)
        )
    tombstoned = (
        await conn.execute(
            text(
                "SELECT target_id FROM memory_tombstones WHERE target_id IN :ids"
            ).bindparams(bindparam("ids", expanding=True)),
            {"ids": [p.target_id for p in parsed]},
        )
    ).scalars()
    blocked = set(tombstoned)
    if blocked:
        raise SourceValidationError(
            "tombstoned source refs: " + ", ".join(sorted(blocked))
        )
    return parsed
