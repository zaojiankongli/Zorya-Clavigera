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
    complete: bool

    def matches(self, value: str) -> bool: ...


@dataclass(frozen=True, slots=True)
class MarkerObjectScope:
    """A bounded lexical object-domain classifier."""

    id: str
    markers: tuple[str, ...]
    query_markers: tuple[str, ...] = ()
    predicate_ids: tuple[str, ...] = ()
    #: 该 scope 的成员标记表是否完整。不完整时 scope 只参与排序，不删除事实。
    complete: bool = False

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

    def is_complete(self, scope_id: str) -> bool:
        """该 scope 是否声明了完整的成员标记表。未知 scope 就地抛错。"""

        for scope in self.scopes:
            if scope.id == scope_id:
                return scope.complete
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
            complete=True,
        ),
        MarkerObjectScope(
            id="food",
            markers=("火锅", "饭", "菜", "面", "肉", "辣", "食物"),
            query_markers=("吃的方面", "食物", "吃"),
            predicate_ids=("likes", "dislikes"),
            complete=False,
        ),
        MarkerObjectScope(
            id="drink",
            markers=("咖啡", "茶", "水", "饮料", "奶", "酒"),
            query_markers=("喝", "饮品", "饮料"),
            predicate_ids=("likes", "dislikes"),
            complete=False,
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


def is_object_scope_complete(
    scope_id: str,
    *,
    registry: ObjectScopeRegistry = DEFAULT_OBJECT_SCOPE_REGISTRY,
) -> bool:
    """Check whether one registered scope declares a complete marker table."""

    return registry.is_complete(scope_id)


@dataclass(frozen=True, slots=True)
class GranularityLevel:
    """One declared granularity level of a predicate's object text.

    Lexical and bounded by design (object-scope-hierarchy-design-20261009): a
    level is recognized solely by its declared markers -- never by gazetteer
    inference -- and ``label`` is the human-readable Chinese word used in the
    honest qualifier when a recorded fact is coarser than the question asked.
    """

    id: str
    label: str
    markers: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("granularity level id must be non-empty")
        if not self.label.strip():
            raise ValueError("granularity level label must be non-empty")
        if not self.markers or any(not marker.strip() for marker in self.markers):
            raise ValueError("granularity level markers must be non-empty")


# Fine → coarse per predicate family. Recognizing a new family or level is a
# one-line declaration here and nowhere else (same shape as the IMPORTANCE_CUES
# family). Predicates without a declaration have no granularity semantics and
# behave exactly as before this table existed.
GRANULARITY_LEVELS: dict[str, tuple[GranularityLevel, ...]] = {
    "lives_in": (
        GranularityLevel(id="neighborhood", label="小区", markers=("小区", "片区", "社区")),
        GranularityLevel(id="city", label="城市", markers=("城市", "市")),
    ),
}


def granularity_levels(predicate: str | None) -> tuple[GranularityLevel, ...]:
    """Declared fine → coarse levels for one predicate, empty when undeclared."""

    if predicate is None:
        return ()
    return GRANULARITY_LEVELS.get(predicate, ())


def query_granularity(predicate: str | None, query: str) -> str | None:
    """The finest declared level the question text asks for.

    Zero SQL, zero Provider: one lookup against the closed declaration table.
    """

    normalized = "".join(query.casefold().split())
    for level in granularity_levels(predicate):
        if any(marker in normalized for marker in level.markers):
            return level.id
    return None



@dataclass(frozen=True, slots=True)
class GranularityGap:
    """One honest qualifier: the asked level and the recorded level, if any.

    ``recorded_level`` is ``None`` when the recorded object declares no level
    at all; the renderer must then say "未记录到" without asserting a coarser
    recorded level (design: memory-query-understanding-20261122).
    """

    asked_level: str
    recorded_level: str | None = None


def granularity_gap(
    predicate: str | None, query: str, object_value: str
) -> GranularityGap | None:
    """The asked level when the recorded object does not declare it.

    The qualifier only appears when the asked level is narrower than the
    predicate's widest declared level. A recorded object that declares the
    asked level is exact; one that declares a coarser level names that level;
    one that declares nothing names no recorded level at all. Facts are never
    refused because of this annotation.
    """

    level_id = query_granularity(predicate, query)
    if level_id is None:
        return None
    levels = granularity_levels(predicate)
    asked_index = next(
        index for index, item in enumerate(levels) if item.id == level_id
    )
    if asked_index == len(levels) - 1:
        return None
    asked = levels[asked_index]
    normalized = "".join(object_value.casefold().split())
    if any(marker in normalized for marker in asked.markers):
        return None
    for coarser in levels[asked_index + 1 :]:
        if any(marker in normalized for marker in coarser.markers):
            return GranularityGap(asked_level=level_id, recorded_level=coarser.id)
    return GranularityGap(asked_level=level_id)


def granularity_label(level_id: str) -> str | None:
    """Human-readable label of one declared granularity level."""

    for levels in GRANULARITY_LEVELS.values():
        for level in levels:
            if level.id == level_id:
                return level.label
    return None
