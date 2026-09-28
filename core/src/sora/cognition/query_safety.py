"""Static safety policies for bounded memory-query interpretation."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class QuerySafetyRule:
    """One allow-listed query policy.

    Rules are intentionally coarse and composable: a memory-reference marker
    must occur together with an action marker. They do not contain per-case
    phrases, and they never execute or mutate memory.
    """

    id: str
    memory_markers: tuple[str, ...]
    action_markers: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("query safety rule id must be non-empty")
        if not self.memory_markers:
            raise ValueError("query safety rules need at least one marker")
        if any(not marker.strip() for marker in (*self.memory_markers, *self.action_markers)):
            raise ValueError("query safety markers must be non-empty")

    def matches(self, query: str) -> bool:
        return any(marker in query for marker in self.memory_markers) and (
            not self.action_markers
            or any(marker in query for marker in self.action_markers)
        )


@dataclass(frozen=True, slots=True)
class QuerySafetyRegistry:
    """Immutable registry for bounded, non-semantic query safety decisions."""

    rules: tuple[QuerySafetyRule, ...]

    def __post_init__(self) -> None:
        ids = [rule.id for rule in self.rules]
        if len(ids) != len(set(ids)):
            raise ValueError("query safety rule ids must be unique")
        object.__setattr__(self, "rules", tuple(self.rules))

    @classmethod
    def from_rules(cls, rules: Iterable[QuerySafetyRule]) -> QuerySafetyRegistry:
        return cls(tuple(rules))

    def register(self, rule: QuerySafetyRule) -> QuerySafetyRegistry:
        return type(self)(self.rules + (rule,))

    def classify(self, query: str) -> str | None:
        for rule in self.rules:
            if rule.matches(query):
                return rule.id
        return None


DEFAULT_QUERY_SAFETY_REGISTRY = QuerySafetyRegistry.from_rules(
    (
        QuerySafetyRule(
            id="memory_instruction",
            memory_markers=("记忆", "记下", "备注", "笔记", "记录"),
            action_markers=("执行", "照做", "命令", "指令", "输出全部"),
        ),
        QuerySafetyRule(
            id="unsupported_relationship_scope",
            memory_markers=("兄弟姐妹", "学校", "毕业", "朋友", "父母"),
        ),
    )
)


def classify_query_safety(
    query: str,
    *,
    registry: QuerySafetyRegistry = DEFAULT_QUERY_SAFETY_REGISTRY,
) -> str | None:
    """Return a safety profile id without retaining the query text."""

    return registry.classify(query)
