from __future__ import annotations

from dataclasses import dataclass

from sora.memory.contract import MemoryCandidate


@dataclass(frozen=True, slots=True)
class PersonRecord:
    name: str
    relation: str
    scope: str
    notes: str = ""


def participants_for_scope(scope: str) -> list[str]:
    if scope.startswith("group:"):
        return [scope.split(":", 1)[1]]
    if scope == "private":
        return ["用户", "早空"]
    return [scope]


def person_from_candidate(candidate: MemoryCandidate) -> PersonRecord | None:
    if candidate.type != "relationship":
        return None
    claim = candidate.claim
    name = str(claim.get("object") or claim.get("value") or "").strip()
    if not name:
        return None
    return PersonRecord(
        name=name,
        relation=str(claim.get("predicate") or "familiar"),
        scope=candidate.scope,
        notes=candidate.narrative,
    )
