"""Evidence-backed, explicitly stated importance for memory ranking.

Importance is a ranking signal, not epistemic confidence. The initial extractor
intentionally recognizes only explicit user language; it does not infer salience
from emotional intensity or preference strength.
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Mapping
from dataclasses import dataclass
from enum import IntEnum, StrEnum


class ImportanceLevel(IntEnum):
    UNSPECIFIED = 0
    IMPORTANT = 1
    CRITICAL = 2


class ImportanceBasis(StrEnum):
    EXPLICIT_IMPORTANCE = "explicit_importance"
    EXPLICIT_BOUNDARY = "explicit_boundary"
    EXPLICIT_DEEMPHASIS = "explicit_deemphasis"


@dataclass(frozen=True, slots=True)
class ImportanceSignal:
    level: ImportanceLevel
    basis: ImportanceBasis


# Every intensity adverb that may precede an importance adjective. Kept as one
# list so a new adverb is added once rather than in three places.
_INTENSITY = r"很|非常|特别|挺|蛮|相当|格外|分外|实在|确实|真的|超|最"

# --- declared cue families -------------------------------------------------
# Each family is declared once and BOTH polarities are built from it. That is the
# whole point. While the affirmative cue and its negation were separate literals
# kept in step by hand, widening one side silently left the other behind, so
# "这不是红线" and "不用记下来" read as CRITICAL and IMPORTANT - asserting a
# priority the user never stated, which is the expensive direction of error. The
# pairing test in tests/test_salience_cues.py is derived from these tuples, so a
# word added to a family is checked in both directions without editing the test.

# Adjectives take an intensifier, because a bare one states no stance
# ("重要性待定", "重要的事后面再说").
_IMPORTANCE_ADJECTIVES = ("重要", "要紧", "关键")
# Verbs take a first-person agent instead. They are transitive, so a bare one has
# no stated subject and fires on passives describing somebody else's doing:
# "不受重视", "不被看重", "没有得到重视", "缺乏重视".
_REGARD_VERBS = ("重视", "看重")
# Boundary nouns take a frame, because bare ones are idiomatic rather than
# personal: "底线思维", "红线意识要增强", "生态保护红线".
_BOUNDARY_NOUNS = ("底线", "红线", "禁区", "雷区", "原则问题", "原则性问题")
# Retention verbs are split by whether the bare token is unambiguous. These are:
# no common compound ends in them, so "记住这个梗" stays an instruction.
_RETENTION_BARE = ("记住", "牢记", "谨记", "别忘", "不要忘", "请勿忘记")
# These are not. They occur inside compounds ("笔记好用", "日记好看", "登记好了")
# and in descriptions of what somebody already did ("他已经记下来了"), so they
# require an imperative frame.
_RETENTION_FRAMED = ("记下来", "记好", "记一记", "记一下")
_RETENTION_FRAME = r"(?:一定要|务必|千万|请|帮我|麻烦|得|要)(?:给我)?"
# Aspect guard. The bare retention verbs are matched without a frame because no
# common *compound* ends in them -- but 了 is not a compound, it is the perfective
# particle, and it turns an instruction into a report of something already done:
#
#     记住这件事   = remember this        (an instruction, a cue)
#     我记住了     = I have remembered it (a statement, NOT a cue)
#
# "我记住了" was reading as IMPORTANT, so the user telling her "I already took
# that in" was stored as the user demanding she retain something. That is the
# expensive direction: a fact about the past becoming a standing priority.
#
# The guard is applied to 记住/牢记/谨记 ONLY, not to the 别忘 family. 别忘 is
# already an imperative ("don't forget"), and "千万别忘了我对花生过敏" is a real
# instruction whose 了 belongs to 忘了 -- the first version guarded the whole
# alternative and silently dropped that row, which the held-out suite caught.
#
# 记住吧 / 记住啊 / 记住哦 stay instructions (they address her), and 记住了吗 is a
# question the interrogative-tail rule already drops.
_RETENTION_PERFECTIVE = r"(?!了)"
# Verbs whose bare form is an instruction, so a trailing 了 reports completion
# instead. Kept separate from the 别忘 family for the reason above.
_RETENTION_COMPLETABLE = ("记住", "牢记", "谨记")
# Priority nouns. Their affirmative side stays hand-written because the two take
# different frames ("是大事" but "重中之重"), so they are pinned by explicit
# polarity tests rather than by the derived pairing test.
_PRIORITY_NOUNS = ("大事", "重中之重")
# Negation that directly modifies a cue. Declared as a tuple, because the heads
# used to be an inline alternation and the double-negation guard kept its own
# narrower five-item copy of them - the same one-sided drift as the 特别 slot.
# With one list, 未必不重要 and 算不上不重要 can no longer be missed while
# 不是不重要 is caught, and a test can enumerate the heads instead of restating them.
#
# Clausal negation ("我不同意这是底线") and reported speech ("他说这件事不重要") are
# not expressible as a prefix: they need clause scope, and get _CLAUSE_OPERATORS.
_NEGATION_HEADS = (
    "不是",
    "并非",
    "并不",
    "又不是",
    "算不上",
    "谈不上",
    "不见得",
    "未必",
    "没那么",
    "不太",
    "不怎么",
    "不再",
    # Bare 不 sorts last because _alts orders by length, and it has to: at the same
    # position 不是 must win over 不 or the negation loses its copula.
    "不",
)
_DEEMPHASIS_VERB_HEADS = ("不必", "不用", "不需要", "无需", "别")
# Copula and determiner filler between a negation and the cue it negates
# ("不是底线", "不算是大事", "不是我的底线", "并不是这条红线").
_NEGATION_FILLER = r"\s*(?:[是算]){0,2}\s*(?:一条|个|我的|这个|那个|这条|那条)?"


def _alts(words: tuple[str, ...]) -> str:
    """Build a grouped alternation, longest alternative first.

    The group is not optional decoration. ``|`` has the lowest precedence in a
    regular expression, so interpolating a bare ``a|b`` after a prefix yields
    ``prefix a`` OR ``b`` -- which silently turned every bare 要紧 and 关键 in the
    language into a de-emphasis cue. Sorting by length makes "longer alternatives
    stay ahead of the shorter ones they subsume" a property of the builder instead
    of a duty of whoever edits a tuple, so reordering a family cannot change which
    span gets reported.
    """

    ordered = sorted(words, key=len, reverse=True)
    return "(?:" + "|".join(re.escape(word) for word in ordered) + ")"


_ADJECTIVE_ALTS = _alts(_IMPORTANCE_ADJECTIVES)
_REGARD_ALTS = _alts(_REGARD_VERBS)
_BOUNDARY_ALTS = _alts(_BOUNDARY_NOUNS)
_RETENTION_BARE_ALTS = _alts(_RETENTION_BARE)
# The completable verbs, each followed by the aspect guard; the 别忘 family is
# matched unguarded because it is already an imperative. Order matters: the
# guarded group must come first, or the unguarded bare alternative would match
# 记住 and leave 了 unconsumed.
_RETENTION_COMPLETABLE_ALTS = (
    "(?:" + "|".join(re.escape(w) for w in _RETENTION_COMPLETABLE) + ")"
    + _RETENTION_PERFECTIVE
)
_RETENTION_IMPERATIVE_ALTS = _alts(
    tuple(w for w in _RETENTION_BARE if w not in _RETENTION_COMPLETABLE)
)
_RETENTION_FRAMED_ALTS = _alts(_RETENTION_FRAMED)
_PRIORITY_ALTS = _alts(_PRIORITY_NOUNS)
# Grouped here rather than written inline: both are interpolated next to other
# terms, and a bare alternation would bind the whole surrounding pattern into its
# last branch.
_NEGATION_PREFIX = _alts(_NEGATION_HEADS)
_DEEMPHASIS_VERB_PREFIX = _alts(_DEEMPHASIS_VERB_HEADS)

# An adverb may sit between a de-emphasis prefix and the retention word. One
# slot, shared by the bare and the framed branch: the family restructure gave it
# to the framed branch only, so "这不用特别记住" stopped reading as a de-emphasis.
# That is the same one-sided drift these shared families exist to prevent, one
# level down - and it was caught by an existing encoding test, not by this
# module's own suite, which is why the pairing test below is derived over the
# retention words with an adverb inserted.
_RETENTION_ADVERBS = ("特别", "太", "那么")
_RETENTION_ADVERB = _alts(_RETENTION_ADVERBS) + "?"

_BOUNDARY_FRAME = r"(?:是|我的|有条|守住|越过|突破|触碰|踩|划)(?:一条|个|我的)?"
_BOUNDARY_TAIL = r"(?:是|在于|不能|不可|不容)"

_BOUNDARY_CUE = re.compile(
    r"重要(?:的)?边界|明确(?:的)?底线|不可逾越(?:的)?底线|禁忌|"
    rf"{_BOUNDARY_FRAME}{_BOUNDARY_ALTS}|{_BOUNDARY_ALTS}{_BOUNDARY_TAIL}|"
    r"绝对不(?:可以|能|行|许)|(?:碰|触碰|越)不得|(?:不能|不可)触碰"
)
_IMPORTANCE_CUE = re.compile(
    rf"(?:{_INTENSITY}|极为?){_ADJECTIVE_ALTS}|"
    # Not redundant with the line above even though 很 is already an intensifier:
    # this alternative starts the span at 对, which is what makes the prefix empty
    # for importance_signal_refers_to_previous_fact. Dropping it would turn
    # "对我来说很重要" from an inherited prior fact into an unattached one.
    rf"对我(?:的日常|来说|而言)很{_ADJECTIVE_ALTS}|"
    rf"(?:我|我们)(?:{_INTENSITY}|也|都|确实|真的|一直|比较)*{_REGARD_ALTS}|"
    rf"(?:{_RETENTION_COMPLETABLE_ALTS}|{_RETENTION_IMPERATIVE_ALTS})|"
    rf"{_RETENTION_FRAME}{_RETENTION_FRAMED_ALTS}|请记一下|"
    r"希望你记得|希望你记住|"
    r"优先级(?:最高|很高|较高|第一|高)|重中之重|"
    r"(?:是|算)(?:一件|个)?大事|马虎不得|含糊不得|怠慢不得"
)
_DEEMPHASIS_CUE = re.compile(
    rf"不{_ADJECTIVE_ALTS}|无所谓|"
    rf"{_DEEMPHASIS_VERB_PREFIX}{_RETENTION_ADVERB}{_RETENTION_BARE_ALTS}|"
    rf"{_DEEMPHASIS_VERB_PREFIX}{_RETENTION_ADVERB}{_RETENTION_FRAMED_ALTS}|"
    rf"{_NEGATION_PREFIX}{_NEGATION_FILLER}(?:{_BOUNDARY_ALTS}|{_PRIORITY_ALTS})|"
    # The adverb slot reuses _INTENSITY instead of its own shorter list. A
    # hand-written "特别|那么|很|非常" left ten declared intensifiers with no
    # negated pair, so "不是真的重要" read as IMPORTANT - the same drift the shared
    # families exist to prevent, one level down.
    rf"{_NEGATION_PREFIX}\s*(?:{_INTENSITY})?(?:{_ADJECTIVE_ALTS}|{_REGARD_ALTS})|"
    r"不用(?:太|那么|特别|很)?在意|不必(?:太)?在意|别(?:太|那么)?在意|"
    r"别(?:太|那么)?当(?:回事|一回事)(?:儿)?|别(?:太)?往心里去|"
    r"(?:不用|别)(?:太)?放在心上|可以忽略|直接忽略|忽略不计|"
    r"随便(?:啦|吧|咯|喽|好了)"
)
# "也不是完全不重要" is a double negation with an adverb in the middle. The
# narrower form missed it and read the clause as de-emphasis, i.e. it inverted the
# user's meaning - the expensive direction of error.
#
# Both groups are derived. The heads come from _NEGATION_PREFIX and the inner
# adjective from the declared family, so widening either side can no longer leave
# this guard behind; it used to hard-code five heads and three adjectives, which is
# how 未必不重要 / 算不上不重要 / 没那么不要紧 were read as a stated retraction -
# demoting a fact the user had just defended, the expensive direction.
#
# The filler group reuses _INTENSITY plus the degree words that are not in it.
# Adding an adverb to _INTENSITY now widens this guard automatically, and widening
# it can only abstain more, which is the cheap direction.
#
# The inner cue word is derived from BOTH negatable families. The guard used to
# cover only the adjectives, so 并不是不重视 / 也未必不看重 read as a stated
# retraction while 并不是不重要 abstained - a user defending a fact got it
# demoted, the same expensive direction one family over (E5, design:
# double-negation-regard-guard-20261010.md). Single negations cannot trip it:
# the pattern requires two independent negation words (a declared head, then a
# literal 不), so 并不重视 stays a de-emphasis. 不得不重视 flips from
# de-emphasis to abstention with this change - "have to value" is not a
# demotion, and no test or dataset pinned the old reading.
_DOUBLE_NEGATION_FILLERS = (
    "完全",
    "说",
    "一点儿",
    "一点",
    "那么",
    # 得 is the modal frame between the two negations of 不得不X ("have to X").
    # Without it the guard cannot see 不得不重视, and the inner 不重视 span
    # reads the sentence as a demotion -- the inverted direction. Widening the
    # fillers can only abstain more, which is the cheap direction.
    "得",
    *_INTENSITY.split("|"),
)
_DOUBLE_NEGATION = re.compile(
    rf"{_NEGATION_PREFIX}\s*{_alts(_DOUBLE_NEGATION_FILLERS)}?\s*"
    rf"不{_alts(_IMPORTANCE_ADJECTIVES + _REGARD_VERBS)}"
)
_ANAPHORIC_HEADS = (
    "这件事",
    "这事",
    "这个",
    "这件",
    "这点",
    "这些",
    "这",
    "它",
)
# A cue the user attaches to something already said. ``encoding`` drops the
# signal entirely when this returns False, so a head missing from the table is a
# silent loss of ranking, not a milder reading: "这事很重要" used to be discarded
# while the longer "这件事很重要" was honoured.
_ANAPHORIC_PREFIX = re.compile(
    rf"^(?:我(?:觉得|认为))?{_alts(_ANAPHORIC_HEADS)}"
    r"(?:(?:是|现在|目前|本身|也|确实|其实|真的|仍然)|"
    r"对我(?:的日常|来说|而言)?)*$"
)
# A cue that ends a question is not a stated priority: "这很重要吗" asks, it
# does not assert. This is a rule over the whole cue table rather than a patch
# on one adjective, so a cue added later inherits it. 吧 is deliberately absent
# - "请记一下吧" is an imperative, not a question. A clause-final 呢 used as a
# softener ("这件事很重要呢") is suppressed too; that is a miss, and a miss
# costs less than asserting a priority the user never stated.
# No leading ^: the guard is applied with match(text, pos), and a ^ anchor binds
# to the start of the whole string rather than to pos, so it would never fire.
_INTERROGATIVE_TAIL = re.compile(r"\s*(?:吗|么|呢|\?|？)")
# A-not-A reduplication is the other question form: "重不重要", "关不关键",
# "算不算大事". It carries no 吗/呢 tail so the guard above cannot see it, and its
# second half is a literal 不 + cue, which the de-emphasis row would otherwise
# read as a stated de-emphasis. A cue starting inside the reduplication is part of
# the question and is skipped; a cue elsewhere in the same sentence is not, so
# "这事很重要，你重不重视" keeps its assertion.
_ALTERNATIVE_QUESTION = re.compile(r"(.)不\1")


@dataclass(frozen=True, slots=True)
class ClauseOperator:
    """One clause-scope operator family and how far its reach extends.

    After an operator of this kind a cue is somebody else's stance, a concession or
    a dispute, so it is not the user's own stated priority. These are not words that
    modify a cue; they govern the clause around it, which no cue pattern can express.
    They are declared as rows rather than left to a caller's pre-filter because
    scripts call ``extract_importance_signal`` directly on arbitrary fixture text and
    would silently get a wrong label.

    ``ends_at_ye`` is the one thing that differs between the families. 就算/即使/哪怕
    set up a correlative pair whose second half carries 也, and the material
    assertion sits *after* that 也: "我就算熬夜也要记住这件事" is the user insisting.
    Dispute verbs and reporters have no such pair, so 也 must not end their reach -
    "他不承认这也是底线" is still somebody else's stance.
    """

    name: str
    pattern: re.Pattern[str]
    ends_at_ye: bool


# 它 is deliberately absent from the reporter subjects: 它说明 reads as "it
# indicates", not as 它 + 说, and 它 is also an anaphoric head in _ANAPHORIC_HEADS,
# so listing it here made "它说明这件事真的很重要" abstain.
# Relation and title nouns are enumerable; a friend's name is not, so
# "张三说这个很重要" stays a known gap that needs a speaker-frame rule rather than a
# longer list. Third-person subject is still required before 说/觉得/认为, so
# "我认为这很重要" keeps firing.
_CLAUSE_OPERATORS: tuple[ClauseOperator, ...] = (
    ClauseOperator(
        name="concessive",
        pattern=re.compile(r"就算|即使|哪怕|纵然|即便"),
        ends_at_ye=True,
    ),
    ClauseOperator(
        name="dispute",
        pattern=re.compile(r"不同意|不认为|不觉得|不承认"),
        ends_at_ye=False,
    ),
    ClauseOperator(
        name="reporter",
        pattern=re.compile(
            r"(?:他|她|他们|她们|大家|别人|有人|人们|妈|妈妈|爸|爸爸|老师|老板|领导|同事|"
            r"朋友|专家|医生|老公|老婆|哥哥|姐姐|弟弟|妹妹|儿子|女儿)"
            r"(?:都|也)?(?:说|讲|觉得|认为|承认)"
        ),
        ends_at_ye=False,
    ),
    # A proper-name speaker: "张三说这个很重要" is Zhang San's priority, not the
    # user's. The closed list above cannot cover names -- there is no noun list
    # that ends in "every Chinese surname plus every nickname" -- so this row
    # recognises the *frame* instead of the vocabulary: a name-like token
    # immediately before a reporting verb.
    #
    # This was a tracked gap in the expensive direction (somebody else's priority
    # stored as the user's). The two failing cases that pinned it are
    # "张三说这个很重要" and "赵五觉得这事很关键".
    #
    # The name token excludes 我 (and 咱) at *every* position, not just at the
    # start. A first attempt used a leading `(?<!我)` lookahead and the wildcard
    # simply began one character later: "我也觉得这很重要" matched as
    # 我[也觉]得, and "对我来说这是大事" matched as 对我说 -- the user's own claims
    # were suppressed, which is the opposite failure and a worse one. Excluding
    # the character inside the class is what actually keeps them readable.
    ClauseOperator(
        name="named_reporter",
        pattern=re.compile(
            r"(?:(?![我咱])[\u4e00-\u9fff]){2,4}"
            r"(?:都|也)?(?:说|讲|觉得|认为|承认)"
        ),
        ends_at_ye=False,
    ),
    ClauseOperator(
        name="reportive",
        pattern=re.compile(r"据说|听说|人家说|据了解"),
        ends_at_ye=False,
    ),
)
_CLAUSE_OPERATOR = re.compile(
    "|".join(f"(?P<{op.name}>{op.pattern.pattern})" for op in _CLAUSE_OPERATORS)
)
_CLAUSE_OPERATOR_BY_NAME = {op.name: op for op in _CLAUSE_OPERATORS}
# Everything that ends an operator's reach: clause punctuation and adversative
# conjunctions. Longest first so 但是 is consumed as one break, not as 但 + noise.
# 、 ： … and the dash end a clause the way a comma does; whitespace is deliberately
# not one - "他说 这件事很重要" is still reported speech, and treating a space as a
# boundary would resurrect it.
_SCOPE_BREAK = re.compile(r"但是|可是|不过|然而|但|可|[，。；！？,;.!?\n、：:…—–]")


_CORRELATIVE_YE = re.compile(r"也")


def _clause_scope_intervals(text: str) -> tuple[tuple[int, int], ...]:
    """Half-open positions where a cue start would be governed by an operator.

    Built once per text, then consulted by bisection. Two separate traps here, both
    measured: looping over every operator for every cue match is
    O(cues x operators), and searching forward for the next scope break *per
    operator* is O(n) whenever an operator has no break left in the text - so
    "就算" repeated 30k times took 36 s on user-controlled input. All break positions
    are therefore collected in one pass and looked up by bisect.

    A cue that *abuts* the operator is outside every interval (the range starts one
    past the operator end): "这个就算我的底线" is 就 + 算是, not the concession 就算, so
    the boundary has to stay readable.
    """

    breaks = sorted({match.start() for match in _SCOPE_BREAK.finditer(text)})
    breaks.append(len(text))
    ye_positions = [match.start() for match in _CORRELATIVE_YE.finditer(text)]
    spans: list[tuple[int, int]] = []
    for match in _CLAUSE_OPERATOR.finditer(text):
        operator = _CLAUSE_OPERATOR_BY_NAME[str(match.lastgroup)]
        index = bisect_left(breaks, match.end())
        next_break = breaks[index]
        ye_index = bisect_left(ye_positions, match.end())
        if operator.ends_at_ye and ye_index < len(ye_positions):
            # 就算…也 is one construction, and it splits the clause into the
            # conceded part and the assertion. A cue *before* the 也 is the
            # concession - "即使很要紧也不能松口" grants 要紧 only to refuse it - so
            # the operator governs up to and including that 也, with no abutting
            # exemption. A cue after it is the user's own claim.
            start = match.end()
            break_at = min(next_break, ye_positions[ye_index])
        else:
            # No correlative to split on, so a cue abutting the operator is part of
            # the operator's own frame: "这个就算我的底线" is 就 + 算是, not 就算.
            start = match.end() + 1
            break_at = next_break
        spans.append((start, break_at + 1))
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if start >= end:
            continue
        if merged and start <= merged[-1][1]:
            if end > merged[-1][1]:
                merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return tuple(merged)


def _governed_by_clause_operator(
    intervals: tuple[tuple[int, int], ...], starts: tuple[int, ...], position: int
) -> bool:
    """Whether ``position`` falls inside a governing interval."""

    index = bisect_right(starts, position) - 1
    return index >= 0 and position < intervals[index][1]




@dataclass(frozen=True, slots=True)
class ImportanceCue:
    """One declared cue pattern and the reading it licenses.

    Recognizing a held-out phrasing is a new row here, not a new branch in
    ``_importance_matches``: the matcher iterates this table and the
    de-emphasis suppression keys off ``signal.basis``, so no row needs special
    casing. Longer alternatives must stay ahead of the shorter ones they
    subsume (``明确的底线`` before ``底线``) so the reported span - and therefore
    "which cue came last" - does not shift when a row is added.

    Cues still have to *state* importance. Inferring salience from emotional
    intensity or preference strength stays out of scope, per the module
    docstring.
    """

    name: str
    pattern: re.Pattern[str]
    signal: ImportanceSignal


IMPORTANCE_CUES: tuple[ImportanceCue, ...] = (
    ImportanceCue(
        name="boundary",
        pattern=_BOUNDARY_CUE,
        signal=ImportanceSignal(
            ImportanceLevel.CRITICAL, ImportanceBasis.EXPLICIT_BOUNDARY
        ),
    ),
    ImportanceCue(
        name="importance",
        pattern=_IMPORTANCE_CUE,
        signal=ImportanceSignal(
            ImportanceLevel.IMPORTANT, ImportanceBasis.EXPLICIT_IMPORTANCE
        ),
    ),
    ImportanceCue(
        name="deemphasis",
        pattern=_DEEMPHASIS_CUE,
        signal=ImportanceSignal(
            ImportanceLevel.UNSPECIFIED, ImportanceBasis.EXPLICIT_DEEMPHASIS
        ),
    ),
)


def _importance_matches(text: str) -> list[tuple[int, int, ImportanceSignal]]:
    if _DOUBLE_NEGATION.search(text):
        return []
    question_spans = tuple(
        span.span() for span in _ALTERNATIVE_QUESTION.finditer(text)
    )
    scope_intervals = _clause_scope_intervals(text)
    scope_starts = tuple(start for start, _ in scope_intervals)
    # Every de-emphasis row contributes spans, not just the first one: a cue
    # table that only honoured one row per basis would make "add a row" a lie
    # for exactly the rows a future extension is most likely to add.
    deemphasis_spans = tuple(
        span
        for cue in IMPORTANCE_CUES
        if cue.signal.basis is ImportanceBasis.EXPLICIT_DEEMPHASIS
        for span in cue.pattern.finditer(text)
    )
    matches: list[tuple[int, int, ImportanceSignal]] = []
    for cue in IMPORTANCE_CUES:
        for match in cue.pattern.finditer(text):
            if _INTERROGATIVE_TAIL.match(text, match.end()):
                continue
            if any(start <= match.start() < end for start, end in question_spans):
                continue
            # Applied to every basis, not just the affirmative ones: a reported
            # "他说这件事不重要" is somebody else's de-emphasis, and recording it as
            # the user's own would demote a fact they never demoted.
            if _governed_by_clause_operator(
                scope_intervals, scope_starts, match.start()
            ):
                continue
            # Not "is EXPLICIT_IMPORTANCE": a boundary row is a positive claim
            # too, and exempting it made "这不是底线" unreadable as a retraction -
            # no de-emphasis span could ever suppress it.
            if cue.signal.basis is not ImportanceBasis.EXPLICIT_DEEMPHASIS and any(
                span.start() <= match.start() and match.end() <= span.end()
                for span in deemphasis_spans
            ):
                continue
            matches.append((match.start(), match.end(), cue.signal))
    return matches


def extract_importance_signal(text: str) -> ImportanceSignal | None:
    """Return the last explicit priority cue in one clause; ambiguity abstains."""
    matches = _importance_matches(text)
    return max(matches, key=lambda item: item[0])[2] if matches else None


def importance_signal_refers_to_previous_fact(text: str) -> bool:
    """Whether the selected cue explicitly points back to a prior assertion."""
    matches = _importance_matches(text)
    if not matches:
        return False
    start, end, signal = max(matches, key=lambda item: item[0])
    prefix = text[:start].strip()
    if _ANAPHORIC_PREFIX.fullmatch(prefix):
        return True
    cue = text[start:end]
    suffix = text[end:].strip()
    if not prefix and not suffix:
        return True
    # "我并不特别重视" / "我不再重视" / "我并不看重" omit the object. After a
    # stated fact, only these explicit de-emphasis forms may inherit the
    # immediately previous assertion; a named object ("我不再重视工作") is a
    # different target.
    return (
        signal.basis is ImportanceBasis.EXPLICIT_DEEMPHASIS
        and prefix == "我"
        and any(word in cue for word in _REGARD_VERBS)
        and not suffix
    )


def importance_signal_from_fields(
    values: Mapping[str, object],
) -> ImportanceSignal | None:
    """Rebuild the typed signal carried by an extracted assertion mapping."""
    if "importance_level" not in values and "importance_basis" not in values:
        return None
    if "importance_level" not in values or "importance_basis" not in values:
        raise ValueError("importance level and basis must be provided together")
    try:
        level = ImportanceLevel(int(values["importance_level"]))
        basis = ImportanceBasis(str(values["importance_basis"]))
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid extracted importance signal") from exc
    return ImportanceSignal(level=level, basis=basis)
