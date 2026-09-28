"""Static object-domain scopes used by typed retrieval intents.

An object scope narrows an already selected predicate without turning memory
values into executable code. The registry is immutable and assembled by the
application, so future domains can be added without changing SQL, provider
adapters, or the Shell.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol


class ObjectScopeRule(Protocol):
    id: str

    def matches(self, value: str) -> bool: ...


@dataclass(frozen=True, slots=True)
class MarkerObjectScope:
    """A bounded lexical object-domain classifier."""

    id: str
    markers: tuple[str, ...]
    query_markers: tuple[str, ...] = ()
    predicate_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("object scope id must be non-empty")
        if not self.markers or any(not marker.strip() for marker in self.markers):
            raise ValueError("object scope markers must be non-empty")
        if any(not marker.strip() for marker in self.query_markers):
            raise ValueError("object scope query markers must be non-empty")
        if any(not predicate.strip() for predicate in self.predicate_ids):
            raise ValueError("object scope predicate ids must be non-empty")

    def matches(self, value: str) -> bool:
        normalized = "".join(value.casefold().split())
        return bool(normalized) and any(marker in normalized for marker in self.markers)

    def applies_to_query(self, query: str, predicate: str | None) -> bool:
        if self.predicate_ids and predicate not in self.predicate_ids:
            return False
        normalized = "".join(query.casefold().split())
        return bool(self.query_markers) and any(
            marker in normalized for marker in self.query_markers
        )


@dataclass(frozen=True, slots=True)
class ObjectScopeRegistry:
    """Immutable allow-listed object-domain registry."""

    scopes: tuple[ObjectScopeRule, ...]

    def __post_init__(self) -> None:
        ids = [scope.id for scope in self.scopes]
        if len(ids) != len(set(ids)):
            raise ValueError("object scope ids must be unique")
        object.__setattr__(self, "scopes", tuple(self.scopes))

    @classmethod
    def from_scopes(cls, scopes: Iterable[ObjectScopeRule]) -> ObjectScopeRegistry:
        return cls(tuple(scopes))

    def register(self, scope: ObjectScopeRule) -> ObjectScopeRegistry:
        return type(self)(self.scopes + (scope,))

    def contains(self, scope_id: str) -> bool:
        return any(scope.id == scope_id for scope in self.scopes)

    def matches(self, scope_id: str, value: str) -> bool:
        for scope in self.scopes:
            if scope.id == scope_id:
                return scope.matches(value)
        raise ValueError(f"unknown object scope: {scope_id}")

    def infer(self, query: str, predicate: str | None) -> str | None:
        """Infer one scope from registered query grammar, or abstain on ties."""

        matches = tuple(
            scope.id
            for scope in self.scopes
            if scope.applies_to_query(query, predicate)
        )
        return matches[0] if len(matches) == 1 else None


DEFAULT_OBJECT_SCOPE_REGISTRY = ObjectScopeRegistry.from_scopes(
    (
        MarkerObjectScope(
            id="color",
            markers=(
                "红",
                "橙",
                "黄",
                "绿",
                "青",
                "蓝",
                "紫",
                "黑",
                "白",
                "灰",
                "粉",
                "棕",
                "褐",
                "金",
                "银",
                "彩色",
            ),
            query_markers=("颜色",),
            predicate_ids=("likes",),
        ),
        MarkerObjectScope(
            id="food",
            markers=("火锅", "饭", "菜", "面", "肉", "辣", "食物"),
            query_markers=("吃的方面", "食物"),
            predicate_ids=("likes", "dislikes"),
        ),
        MarkerObjectScope(
            id="drink",
            markers=("咖啡", "茶", "水", "饮料", "奶", "酒"),
            query_markers=("喝", "饮品", "饮料"),
            predicate_ids=("likes", "dislikes"),
        ),
    )
)


def matches_object_scope(
    scope_id: str,
    value: str,
    *,
    registry: ObjectScopeRegistry = DEFAULT_OBJECT_SCOPE_REGISTRY,
) -> bool:
    """Check one object against a registered scope without guessing a fact."""

    return registry.matches(scope_id, value)


def infer_object_scope(
    query: str,
    predicate: str | None,
    *,
    registry: ObjectScopeRegistry = DEFAULT_OBJECT_SCOPE_REGISTRY,
) -> str | None:
    """Infer a unique object domain through the static registry."""

    return registry.infer(query, predicate)
