from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from sora.memory.scope import AccessContext, MemoryScope

MEMORY_CONTRACT_VERSION = "1.0"

MEMORY_TYPES: tuple[str, ...] = (
    "fact",
    "episode",
    "relationship",
    "self",
    "plan",
    "skill",
    "emotion",
    "social",
)

MEMORY_SCOPES: tuple[str, ...] = ("private", "group", "world", "self")

MEMORY_PRIVACY: tuple[str, ...] = ("public", "private", "sensitive", "never_share")

MEMORY_STATES: tuple[str, ...] = (
    "active",
    "superseded",
    "retracted",
    "archived",
    "forgotten",
)


@dataclass(frozen=True, slots=True)
class MemoryEvent:
    kind: str
    source: str
    scope: str = "private"
    privacy: str = "private"
    occurred_at: datetime | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    event_id: str | None = None


@dataclass(frozen=True, slots=True)
class MemoryCandidate:
    type: str
    scope: str
    privacy: str
    claim: dict[str, str]
    narrative: str
    occurred_at: datetime | None = None
    source: str = ""
    confidence: float = 1.0
    strength: float = 1.0
    decay_profile: str = "default"
    scope_tags: MemoryScope | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class MemoryQuery:
    text: str = ""
    entities: tuple[str, ...] = ()
    time_range: tuple[datetime | None, datetime | None] = (None, None)
    emotion: str | None = None
    scope: str | None = None
    privacy_allow: tuple[str, ...] = ("public", "private", "sensitive")
    budget: int = 8
    diversity: int = 1
    access: AccessContext | None = None


@dataclass(frozen=True, slots=True)
class MemoryHit:
    item: dict[str, Any]
    score: float
    reasons: tuple[str, ...]
    source: str


@dataclass(frozen=True, slots=True)
class MemoryResult:
    hits: tuple[MemoryHit, ...]
    truncated: bool
    trace: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ForgetRequest:
    ids: tuple[str, ...] = ()
    scope: str | None = None
    time_range: tuple[datetime | None, datetime | None] = (None, None)
    entity: str | None = None
    hard: bool = False
    suppress: bool = False
    topic: str | None = None


@dataclass(frozen=True, slots=True)
class ForgetResult:
    removed: int
    mode: str


@dataclass(frozen=True, slots=True)
class ConsolidateReport:
    episodes_created: int
    items_updated: int
    skipped: int


@dataclass(frozen=True, slots=True)
class MemoryStats:
    items: int
    events: int
    by_scope: dict[str, int]
    by_type: dict[str, int]
    forgotten: int
    traces: int


@runtime_checkable
class MemoryPort(Protocol):
    async def observe(self, event: MemoryEvent) -> str: ...

    async def remember(self, candidate: MemoryCandidate) -> str | None: ...

    async def recall(self, query: MemoryQuery) -> MemoryResult: ...

    async def forget(self, request: ForgetRequest) -> ForgetResult: ...

    async def consolidate(self, scope: str, now: datetime) -> ConsolidateReport: ...

    async def decay(self, now: datetime) -> dict[str, int]: ...

    async def stats(self) -> MemoryStats: ...

    async def health(self) -> bool: ...