"""Shared assertion cardinality rules for memory extraction and storage."""

from __future__ import annotations

import re

MULTI_VALUED_PREDICATES = frozenset(
    {
        "likes", "dislikes", "name_avoid", "sensitive_to", "has_pet",
        "routine", "skill", "possession",
    }
)

# Predicates whose value is a verb phrase, not a noun phrase. The precision guard that
# rejects a value carrying a further predication (都/挺/很/叫…) encodes "an object is a
# noun phrase", which is right for 喜欢/养 and for 技能 (我做饭挺在行 -- the object is
# 做饭) but wrong for 作息: 「我平时十二点以后都睡不着」 states a routine and 都 belongs to
# it. Scoped to routine alone on purpose: widening it to skill let
# 「我养花种草都挺在行的」 store skill/养花种草都, which the gate caught.
VERB_PHRASE_PREDICATES = frozenset({"routine"})


def alternation(words: tuple[str, ...]) -> str:
    """Build a grouped alternation, longest alternative first.

    The group is not decoration: ``|`` has the lowest precedence, so interpolating a
    bare ``a|b`` after a prefix yields ``prefix a`` OR ``b``. Sorting longest-first
    makes "a longer word stays ahead of the shorter one it subsumes" a property of the
    builder instead of a duty of whoever edits the tuple.
    """

    ordered = sorted(words, key=len, reverse=True)
    return "(?:" + "|".join(re.escape(word) for word in ordered) + ")"
