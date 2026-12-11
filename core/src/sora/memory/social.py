from __future__ import annotations

from dataclasses import dataclass

from sora.memory.contract import MemoryCandidate
from sora.memory.scope import is_group_scope, is_person_scope


@dataclass(frozen=True, slots=True)
class PersonRecord:
    name: str
    relation: str
    scope: str
    notes: str = ""


def participants_for_scope(scope: str) -> list[str]:
    if is_group_scope(scope):
        return [scope.split(":", 1)[1]]
    if is_person_scope(scope):
        return [scope.split(":", 1)[1], "早空"]
    if scope == "private":
        return ["用户", "早空"]
    return [scope]


def speaker_from_candidate(candidate: MemoryCandidate) -> PersonRecord | None:
    """谁说了这句话：群里的发言人、私聊她的朋友各自成一条人物记录。

    主人自己的私聊（``private``）不在这里登记：主人不是「他人」。
    """

    group = is_group_scope(candidate.scope)
    if not group and not is_person_scope(candidate.scope):
        return None
    speaker = str(candidate.extra.get("speaker") or "").strip()
    if not speaker:
        return None
    return PersonRecord(
        name=speaker,
        relation="group_member" if group else "friend",
        scope=candidate.scope,
        notes=candidate.narrative,
    )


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
