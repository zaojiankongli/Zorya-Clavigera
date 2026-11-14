"""Shared assertion cardinality rules for memory extraction and storage."""

from __future__ import annotations

import re

MULTI_VALUED_PREDICATES = frozenset(
    {
        "likes", "dislikes", "name_avoid", "sensitive_to", "has_pet",
        "routine", "skill", "possession",
        # 人际与近况（memory-system-upgrade 20261110）：每一个人、每一段经历、
        # 每一个计划、每一种身体状态都可以并存，所以全部是多值。把它们做成单值
        # 会让第二次陈述顶掉第一次，而「我既头疼又嗓子疼」是两条真事实。
        "relation_person", "pet_name", "upcoming_plan", "health_state",
        "recent_event", "milestone",
    }
)

# Predicates whose value is a verb phrase, not a noun phrase. The precision guard that
# rejects a value carrying a further predication (都/挺/很/叫…) encodes "an object is a
# noun phrase", which is right for 喜欢/养 and for 技能 (我做饭挺在行 -- the object is
# 做饭) but wrong for 作息: 「我平时十二点以后都睡不着」 states a routine and 都 belongs to
# it. Scoped to routine alone on purpose: widening it to skill let
# 「我养花种草都挺在行的」 store skill/养花种草都, which the gate caught.
#
# 计划、近况与身体状态同属这一类：值本身就是一个动作短语（去面试 / 加班到两点 /
# 睡不好），把 很/都 当成「值跑出了对象」会把这些真事实整条否决。它们仍然经过
# 同一条 _VALUE_HEAD 与依赖值守卫，所以「我明天会很忙」照旧弃权。
VERB_PHRASE_PREDICATES = frozenset(
    {"routine", "upcoming_plan", "health_state", "recent_event"}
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
