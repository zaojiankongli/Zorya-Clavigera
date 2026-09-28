"""Shared assertion cardinality rules for memory extraction and storage."""

from __future__ import annotations

MULTI_VALUED_PREDICATES = frozenset(
    {"likes", "dislikes", "name_avoid", "sensitive_to", "has_pet"}
)
