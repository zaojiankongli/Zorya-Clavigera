from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from sora.memory.contract import MemoryCandidate

DEFAULT_PER_SCOPE = 20
DEFAULT_GLOBAL_CAP = 200
DEFAULT_TTL_S = 1800.0


@dataclass
class _Entry:
    candidate: MemoryCandidate
    added_at: float


@dataclass
class ShortTermBuffer:
    per_scope: int = DEFAULT_PER_SCOPE
    global_cap: int = DEFAULT_GLOBAL_CAP
    ttl_s: float = DEFAULT_TTL_S
    _scopes: dict[str, deque[_Entry]] = field(default_factory=dict)

    def push(self, candidate: MemoryCandidate, now: float) -> None:
        entries = self._scopes.setdefault(candidate.scope, deque())
        entries.append(_Entry(candidate=candidate, added_at=now))
        while len(entries) > self.per_scope:
            entries.popleft()
        total = sum(len(value) for value in self._scopes.values())
        if total > self.global_cap:
            self._evict_lowest(now)

    def drain(self, scope: str, now: float) -> list[MemoryCandidate]:
        entries = self._scopes.get(scope, deque())
        self._sweep(now)
        result = [entry.candidate for entry in entries]
        entries.clear()
        return result

    def sweep(self, now: float) -> int:
        before = sum(len(value) for value in self._scopes.values())
        self._sweep(now)
        after = sum(len(value) for value in self._scopes.values())
        return before - after

    def stats(self) -> dict:
        return {
            "scopes": len(self._scopes),
            "entries": sum(len(value) for value in self._scopes.values()),
        }

    def _sweep(self, now: float) -> None:
        for scope, entries in list(self._scopes.items()):
            while entries and now - entries[0].added_at > self.ttl_s:
                entries.popleft()
            if not entries:
                self._scopes.pop(scope, None)

    def _evict_lowest(self, now: float) -> None:
        weakest_scope = None
        weakest_strength = None
        for scope, entries in self._scopes.items():
            for entry in entries:
                if weakest_strength is None or entry.candidate.strength < weakest_strength:
                    weakest_scope = scope
                    weakest_strength = entry.candidate.strength
        if weakest_scope is not None and self._scopes.get(weakest_scope):
            self._scopes[weakest_scope].popleft()