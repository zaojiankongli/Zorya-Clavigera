from __future__ import annotations

from dataclasses import dataclass

from sora.memory.contract import MemoryCandidate, MemoryHit


@dataclass(frozen=True, slots=True)
class MemoryContext:
    scope: str
    short_term: tuple[MemoryCandidate, ...] = ()
    relevant: tuple[MemoryHit, ...] = ()


def build_context(
    scope: str,
    short_term: tuple[MemoryCandidate, ...] = (),
    relevant: tuple[MemoryHit, ...] = (),
) -> MemoryContext:
    return MemoryContext(scope=scope, short_term=short_term, relevant=relevant)
