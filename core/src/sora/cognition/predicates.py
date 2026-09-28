"""Shared assertion cardinality rules for memory extraction and storage."""

from __future__ import annotations

import re

MULTI_VALUED_PREDICATES = frozenset(
    {"likes", "dislikes", "name_avoid", "sensitive_to", "has_pet"}
)


def alternation(words: tuple[str, ...]) -> str:
    """Build a grouped alternation, longest alternative first.

    The group is not decoration: ``|`` has the lowest precedence, so interpolating a
    bare ``a|b`` after a prefix yields ``prefix a`` OR ``b``. Sorting longest-first
    makes "a longer word stays ahead of the shorter one it subsumes" a property of the
    builder instead of a duty of whoever edits the tuple.
    """

    ordered = sorted(words, key=len, reverse=True)
    return "(?:" + "|".join(re.escape(word) for word in ordered) + ")"
