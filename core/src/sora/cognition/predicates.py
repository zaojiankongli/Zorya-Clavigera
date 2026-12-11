"""Shared assertion cardinality rules for memory extraction and storage."""

from __future__ import annotations

import re

from sora.cognition.vocabulary import PREDICATES

#: 多值谓词。唯一声明在 vocabulary 模块的 ``multi_valued``，这里只是派生视图。
MULTI_VALUED_PREDICATES = frozenset(
    spec.id for spec in PREDICATES if spec.multi_valued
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
#: 值是动作短语而不是名词短语的谓词。唯一声明在 vocabulary 模块的 ``verb_phrase``。
VERB_PHRASE_PREDICATES = frozenset(
    spec.id for spec in PREDICATES if spec.verb_phrase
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
