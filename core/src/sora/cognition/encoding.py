"""Bounded, local rules for explicit Chinese user assertions and promises.

These templates deliberately abstain on ambiguous wording. They do not perform
open-domain semantic analysis, resolve pronouns, or expand preference lists.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sora.cognition.predicates import (
    MULTI_VALUED_PREDICATES,
    VERB_PHRASE_PREDICATES,
    alternation,
)
from sora.cognition.salience import (
    ImportanceSignal,
    extract_importance_signal,
    importance_signal_refers_to_previous_fact,
)

_QUOTE_PAIRS = {'"': '"', "'": "'", "`": "`", "“": "”", "‘": "’", "「": "」", "『": "』"}
_MASK = "\x00"
_BLOCKQUOTE = re.compile(r"(?m)^[ \t]*>[^\n]*(?:\n(?![ \t]*\r?$)[^\n]+)*")
_SENTENCES = re.compile(r"[^。.!！?？]+[。.!！?？]*")
_CLAUSES = re.compile(r"[，,；;：:\n]|(?:而且|并且|但是|不过|另外|同时|还有|以及|但|和)(?=\s*我)")
_LEADING = re.compile(
    r"^(?:(?:你好|您好|记住|请记住|请记一下|更正一下|纠正一下|其实|现在|目前|以后|"
    r"而且|并且|但是|不过|另外|同时|还有|但)\s*[：:,，]?\s*)*"
)
_FICTION = re.compile(r"角色扮演|角色设定|扮演|假装|演戏|剧本|台词|故事里|故事中|小说里|小说中")
_OPEN_FRAME = re.compile(
    r"(?:说|说道|说过|问|写道|声称|表示|转述|引用|假设|假如|举例|例如|比如)"
    r"\s*[:：]\s*(?!\s*\x00)"
)
# Scope direction, not a second word list. A hedge or report colours what *follows* it,
# so it may only disqualify its own clause and the clauses after it: 「我喜欢摄影，也许
# 周末会下雨。」 states a hobby and then wonders about the weather, and reading the whole
# sentence as uncertain made a comma decide whether a fact existed. 开玩笑/翻译/这句话
# point the other way -- they disown or reframe what was already said -- so those still
# suppress the entire sentence. Each family is declared once and interpolated by name;
# :data:`_NON_ASSERTION` is their union, so the two scopes cannot drift apart.
_HEDGES = (
    "如果", "假如", "假设", "假定", "倘若", "要是", "即使", "若是", "也许", "或许",
    "可能", "大概", "好像", "似乎", "听说", "据说", "传闻", "举例", "比如", "例如", "比方",
)
# Reporting is a shape rather than a word: the verb only disqualifies what follows when
# a comma or colon hands over to it (他说， / 朋友说： / 写道，). The hand-over punctuation is
# optional at end of clause because the clause splitter has already consumed it -- 朋友说，
# 我叫阿策 reaches this pattern as the bare clause 朋友说, and a reporting verb that cannot
# match its own clause would hand the reported sentence back as the user's fact.
_REPORTING = (
    r"(?:他|她|他们|她们|有人|别人)说",
    r"(?:说|说道|说过|说了|问|写道|写着|声称|表示|提到|告诉我)\s*(?:[，,:：]|$)",
)
_DISAVOWALS = (
    "这句话", "例句", "翻译", "复述", "转述", "引用", "转告",
    "开玩笑", "骗你", "不是真的", "并非事实",
)
_HEDGE = re.compile(rf"{alternation(_HEDGES)}|(?:{'|'.join(_REPORTING)})")
_DISAVOWAL = re.compile(alternation(_DISAVOWALS))
_NON_ASSERTION = re.compile(rf"(?:{_HEDGE.pattern})|(?:{_DISAVOWAL.pattern})")
_QUESTION = re.compile(
    r"[?？吗么呢吧]|是否|是不是|会不会|能不能|可不可以|对不对|好不好|"
    r"为什么|怎么|怎样|如何|什么|谁|哪|多少"
)
_VALUE = r"[^\s，,。.!！?？；;：:\x00\"'`“”‘’「」『』（）()\[\]{}]"
# Shared slots. Each is declared once here and interpolated by name, so a degree word
# or a season is one list edit rather than an edit to every frame that reads the slot.
# The generality dataset (evals/extractor_generality_cn_v1.json) measures what these
# families still miss.
_DEGREE = ("最", "很", "非常", "特别", "超", "太", "真的", "比较")
_HABIT = ("平时", "平常", "一般", "通常", "最近", "现在", "下班后", "周末")
# Only adverbs that make a sentence habitual. 现在/最近 are excluded on purpose:
# 「我现在有点累」 is a state, and storing it as 作息 would be an invented pattern.
_ROUTINE_ADVERBS = (
    "平时", "平常", "每天", "每天早上", "每天晚上", "一般", "通常",
    "周末", "工作日", "下班后", "晚上", "早上",
)
_SEASONS = (
    "春天", "夏天", "秋天", "冬天", "春季", "夏季", "秋季", "冬季",
    "春", "夏", "秋", "冬",
)
_REACTIONS = ("起疹子", "起红疹", "起红点", "长痘", "拉肚子", "不舒服", "难受", "过敏", "有反应")
_OCCUPATION_SUFFIX = (
    "工程师", "设计师", "程序员", "产品经理", "数据分析师", "分析师", "老师", "教师",
    "医生", "护士", "会计", "运营", "策划", "研究员", "律师", "销售",
)
# 爱 is also the first half of 爱人 (spouse) and 爱好 (hobby). Reading those as
# 爱 + object turned 「我爱人做会计」 into likes:人做会计, which is the expensive
# direction: a fact the user never claimed about themselves.
_AMBIGUOUS_AFTER_AIS = ("人", "好")
# Words that mark a further predication, never a noun phrase. A value carrying one of
# these has run past the object into a clause: 花种草都挺在行的, 狗叫豆豆.
_FURTHER_PREDICATION = ("都", "挺", "在行", "很", "需要", "叫", "得")
_QUANTIFIER_HEAD = re.compile(r"^(?:[一两三四五六七八九十几\d]+(?:只|条|个|头|群|窝|匹|棵))")
# Concrete classifiers only, and the frame consumes them itself. 个/件 are how a
# thought or a task reads (我有一个问题 / 我有一件事想说), so a possession frame built
# on them would store an intention as an owned object; 只/条/头/棵 belong to has_pet.
_POSSESSION_CLASSIFIERS = ("台", "辆", "部", "架", "本", "套", "副", "枚", "张", "双", "块")
# The noun a cleft names between 的 and 是 (我喜欢的歌手是陈绮贞). A negation marker is
# excluded on purpose: if 不 could be the head, 「我喜欢的不是咖啡」 would be consumed as a
# positive likes/咖啡 instead of falling through to the veto guard.
_CLEFT_HEAD = r"[^\s，,。.!！?？；;：:\x00\"'`“”‘’「」『』（）()\[\]{}不没别是]"
# 数词+量词 opening a possession. Kept separate from _QUANTIFIER_HEAD on purpose: that
# one strips a prefix off an already-captured value for every multi-valued predicate, so
# teaching it 台/辆 would also strip 「一辆」 inside unrelated objects. The possession
# frame consumes this itself instead.
_POSSESSION_HEAD = re.compile(
    r"[一两三四五六七八九十几\d]+(?:" + "|".join(_POSSESSION_CLASSIFIERS) + r")"
)
# A value opening with an aspect or degree marker has swallowed the verb's own tail:
# under the 做 frame, 「我做了五年数据清洗」 hands back 了五年数据清洗. Duration heads
# are blocked for the same reason -- no object a person names begins with 五年.
_VALUE_HEAD = re.compile(
    r"^(?:了|过|得|的|地|很|都|挺|[一两三四五六七八九十几\d]+(?:年|个月|周|天))"
)
# Aspect sits between the verb and the object (养过猫, 喜欢过咖啡, 做了客服). Frames
# consume it themselves so a value never has to carry it.
_ASPECT = r"(?:了|过|着)?"
_DEGREE_ALT = alternation(_DEGREE) + "?"
_HABIT_ALT = alternation(_HABIT) + "?"
# A duration sits on either side of the skill (做了五年数据清洗 / 写 Python 五年了).
_DURATION = r"[一两三四五六七八九十几\d]+(?:年|个月)"
_RULES = (
    (
        "name_avoid",
        re.compile(rf"(?:请)?(?:别|不要)(?:再)?(?:叫|称呼)我\s*(?P<value>{_VALUE}{{1,16}})"),
    ),
    (
        "name",
        re.compile(
            rf"(?:我叫(?:作)?|我的(?:名字|姓名|昵称)(?:是|叫)|"
            rf"(?:请(?:你)?|你可以)?叫我|(?:请)?称呼我)\s*(?P<value>{_VALUE}{{1,16}})"
        ),
    ),
    # Season preference precedes the general preference frames: the retrieval side
    # filters 她喜欢哪个季节 on likes_season, so storing 秋天 as a plain likes fact
    # answers nothing.
    (
        "likes_season",
        re.compile(
            rf"我(?:还|也)?{_DEGREE_ALT}喜欢(?:的)?季节(?:是|为|就是)?\s*"
            rf"(?P<value>{_VALUE}{{1,24}})"
        ),
    ),
    (
        "likes_season",
        re.compile(rf"我(?:还|也)?{_DEGREE_ALT}喜欢(?P<value>{alternation(_SEASONS)})(?:季)?"),
    ),
    (
        "dislikes",
        re.compile(rf"我不再喜欢\s*(?P<value>{_VALUE}{{1,24}}?)(?:了)?"),
    ),
    (
        "dislikes",
        re.compile(rf"我(?:也|还)?(?:不喜欢|讨厌)(?P<value>{_VALUE}{{1,24}})"),
    ),
    (
        "dislikes",
        re.compile(
            rf"我{_DEGREE_ALT}(?:不太|不怎么|不能)(?:能)?(?:吃|喝)(?P<value>{_VALUE}{{1,24}}?)"
            rf"(?:的)?(?:了)?"
        ),
    ),
    (
        "sensitive_to",
        re.compile(
            rf"我(?:对|对于)\s*(?P<value>{_VALUE}{{1,24}}?)(?:也|都)?{_DEGREE_ALT}?"
            rf"(?:敏感|过敏|有反应|不耐)"
        ),
    ),
    (
        "sensitive_to",
        re.compile(
            rf"我(?:吃|喝|闻|接触到)(?P<value>{_VALUE}{{1,24}}?)(?:会|就)"
            rf"{alternation(_REACTIONS)}"
        ),
    ),
    (
        "sensitive_to",
        re.compile(rf"我(?P<value>{_VALUE}{{1,24}}?)不耐(?:受)?"),
    ),
    (
        "skill",
        re.compile(rf"我(?P<value>{_VALUE}{{1,24}}?)(?:很|比较|还挺|蛮|挺)?在行(?:的)?"),
    ),
    (
        "skill",
        re.compile(
            rf"我(?:做|写|学|玩|画|跑)(?:了|过)?{_DURATION}"
            rf"\s*(?P<value>{_VALUE}{{1,24}})(?:\s*了)?"
        ),
    ),
    (
        "works_as",
        re.compile(
            rf"我(?:以前|之前|现在|目前)?(?:是|在)?(?:一名|一位|一个|个)?(?:做|从事)"
            rf"{_ASPECT}\s*(?P<value>{_VALUE}{{1,24}}?)(?:的)?(?:工作)?"
        ),
    ),
    (
        "works_as",
        re.compile(
            rf"我(?:是|现为|目前是)(?:一名|一位|一个|个)?(?P<value>{_VALUE}{{1,24}}?"
            rf"{alternation(_OCCUPATION_SUFFIX)})"
        ),
    ),
    (
        "works_as",
        re.compile(rf"我(?:是|做)(?P<value>{_VALUE}{{1,24}}?)(?:方向的|方向|专业的)"),
    ),
    # Cleft structure (我喜欢的歌手是陈绮贞) sits ahead of the general preference frame
    # because that frame's greedy value starts at 的, gets vetoed by the leading-aspect
    # guard, and a veto is neither stored nor handed to the semantic path -- the clause
    # disappeared entirely. This frame eats the 的 + optional head noun + 是 itself so the
    # value is only the thing named. The head may not be 不/没/别/是, so 「我喜欢的不是
    # 咖啡」 still falls through to the general frame and is vetoed rather than stored.
    (
        "likes",
        re.compile(
            rf"我(?:也|还)?{_HABIT_ALT}{_DEGREE_ALT}"
            rf"(?:喜欢|喜爱|爱(?!{alternation(_AMBIGUOUS_AFTER_AIS)})){_ASPECT}的"
            rf"(?:{_CLEFT_HEAD}{{0,12}}?)是\s*(?P<value>{_VALUE}{{1,24}})"
        ),
    ),
    (
        "likes",
        re.compile(
            rf"我(?:也|还)?{_HABIT_ALT}{_DEGREE_ALT}(?:喜欢|喜爱|爱(?!{alternation(_AMBIGUOUS_AFTER_AIS)}))"
            rf"{_ASPECT}(?P<value>{_VALUE}{{1,24}})"
        ),
    ),
    (
        "likes",
        re.compile(
            rf"我(?:对|对于)\s*(?P<value>{_VALUE}{{1,24}}?)(?:也)?{_DEGREE_ALT}?"
            rf"(?:着迷|痴迷|上瘾|感兴趣)"
        ),
    ),
    ("likes", re.compile(rf"我(?:最近|现在)?迷上了(?P<value>{_VALUE}{{1,24}})")),
    (
        "likes",
        re.compile(rf"我(?:最大)?(?:的)?爱好(?:是|为)\s*(?P<value>{_VALUE}{{1,24}})"),
    ),
    (
        "has_pet",
        re.compile(rf"我(?:家里|家中|家)?(?:也)?养(?:了|着|过)?\s*(?P<value>{_VALUE}{{1,16}})"),
    ),
    (
        "has_pet",
        re.compile(
            rf"我(?:家里|家中|家)(?:里)?(?:也)?有(?:了)?(?:只|一只)?(?P<value>{_VALUE}{{1,16}})"
        ),
    ),
    (
        "origin",
        re.compile(rf"我(?:的)?老家(?:在|是|就是)?\s*(?P<value>{_VALUE}{{1,24}})"),
    ),
    # Ownership needs a concrete classifier, which the frame eats before the value. 个/件
    # are deliberately absent: 我有一个问题/一件事想说/一个想法 are thoughts and tasks
    # someone merely has, and the abstain cases for them are what pin that exclusion.
    # 只/条/头/棵 stay in has_pet where they already live. The classifier is consumed
    # rather than left for the multi-valued stripper, because _QUANTIFIER_HEAD is shared
    # by every multi-valued predicate and widening it would edit their objects too.
    (
        "possession",
        re.compile(
            rf"我(?:也|还)?有(?:了)?\s*(?P<classifier>{_POSSESSION_HEAD.pattern})"
            rf"(?P<value>{_VALUE}{{1,20}})"
        ),
    ),
    # Team size or make-up. 我带的团队很拼 is a state, not a roster: the value there starts
    # with 很 and _VALUE_HEAD vetoes the whole clause rather than adding an exemption.
    (
        "team",
        re.compile(
            rf"我(?:管理|负责|带领|带)(?:的|了|着)?团队(?:有|是|一共|大概|差不多)?\s*"
            rf"(?P<value>{_VALUE}{{1,20}})"
        ),
    ),
    (
        "team",
        re.compile(
            rf"我(?:管理|带领)(?:的|了|着)?(?:一个|一支|一支小|一个小的)?团队\s*"
            rf"(?:有|是|一共)?\s*(?P<value>{_VALUE}{{1,20}})"
        ),
    ),
    # Habitual adverbs only. 现在/最近 are deliberately excluded: 「我现在有点累」 is a
    # transient state, and storing it as a routine would be the expensive direction.
    (
        "routine",
        re.compile(
            rf"我(?:{alternation(_ROUTINE_ADVERBS)})(?:{alternation(_HABIT)})?"
            rf"(?:一般|通常)?\s*(?P<value>{_VALUE}{{1,24}})"
        ),
    ),
    ("lives_in", re.compile(rf"我住(?:在)?\s*(?P<value>{_VALUE}{{1,24}})")),
)
_DEPENDENT_VALUE = re.compile(r"^(?:的|得|地|了$|在$|作$)|我(?:叫|喜欢|不喜欢|不再喜欢|讨厌|住)")
_NOT_A_NOUN_PHRASE = re.compile(alternation(_FURTHER_PREDICATION))
_NOT_A_NAME = re.compile(r"^(?:你|他|她|它|了|醒|来|去)")
_INTENTION_LEADING = re.compile(r"^(?:(?:你好|您好|记住|请记住|请记一下)\s*[：:,，]?\s*)*")
_CONTINUE_INTENTION = re.compile(
    r"下次(?:我们)?(?P<cue>.+?)的时候(?:请)?提醒我(?P<action>.+)$"
)
_TIME_THEN_REMIND = re.compile(
    r"(?:请)?(?:记得)?(?P<when>明天|后天|今晚)提醒我(?P<action>.+)$"
)
_REMIND_THEN_TIME = re.compile(
    r"(?:请)?提醒我(?P<when>明天|后天|今晚)(?P<action>.+)$"
)
_NEXT_REMIND = re.compile(r"(?:请)?(?:记得)?(?P<when>下次|以后)提醒我(?P<action>.+)$")
_TRAILING_PUNCT = re.compile(r"[。.!！?？，,、；;]+$")
# A sentence-final 了 is the verb's change-of-state marker, never part of the object:
# under 不喜欢 and 养 it turned 「我不喜欢咖啡了」 into dislikes/咖啡了, which then failed to
# collide with the stored likes/咖啡 and left the retracted fact answerable. Only 了: 着
# belongs inside an object (我喜欢坐着), and 过 is consumed by the frames that carry it.
_TRAILING_CHANGE_OF_STATE = re.compile(r"了$")
# Withdrawal frames: a negation of a predicate that can already be stored. Negation is
# invisible to the rule table (「我没有养猫」 matches no frame), so nothing ever took the
# stored has_pet/猫 back -- the user corrected themselves and the companion kept answering
# the old fact. These frames name the predicate they retire instead of inventing a
# negative one, so no new vocabulary reaches the store, the retrieval labels or the shell.
# The 我 anchor stays required after _LEADING stripping, which only removes a leading
# 以后/现在 when it opens the clause (「以后我不养猫了」 still keeps its 我).
_WITHDRAWAL_FRAMES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "has_pet",
        re.compile(
            rf"我(?:已经|早就|早|现在|目前|以后|今后|将来)?(?:就)?(?:没有|没|不再|不)(?:再)?"
            rf"养(?:了|着|过)?\s*(?P<value>{_VALUE}{{1,16}}?)(?:了)?"
        ),
    ),
)


def _mask_quotes(message: str) -> str:
    """Keep quoted punctuation from creating new assertion boundaries."""
    # An unmarked continuation line can still belong to a Markdown quotation.
    message = _BLOCKQUOTE.sub(lambda match: _MASK * len(match.group()), message)
    masked: list[str] = []
    closing: list[str] = []
    for char in message:
        if closing:
            if char == closing[-1]:
                closing.pop()
            elif char in _QUOTE_PAIRS and char not in {'"', "'", "`"}:
                closing.append(_QUOTE_PAIRS[char])
            masked.append(_MASK)
        elif char in _QUOTE_PAIRS:
            closing.append(_QUOTE_PAIRS[char])
            masked.append(_MASK)
        else:
            masked.append(char)
    return "".join(masked)


def _claimable_sentences(text: str) -> list[list[tuple[str, ImportanceSignal | None]]]:
    """The clauses every extraction strategy may consider, grouped per sentence.

    Shared by the rule table and by :func:`unclaimed_clauses` so a second strategy
    cannot grow its own idea of what counts as a claim: fictional framing, an open
    frame after a colon, reported/hypothetical/uncertain wording and questions are
    suppressed here, once, for everyone. The uncertainty and reporting families suppress
    from the clause that carries them to the end of the sentence; questions and
    disavowals suppress the whole sentence. Leading tokens are already stripped; empty
    clauses are kept because the salience pass treats them as "the cue rode on the
    previous clause".
    """
    masked = _mask_quotes(text.strip())
    if not masked or _FICTION.search(masked) or _OPEN_FRAME.search(masked):
        return []
    sentences: list[list[tuple[str, ImportanceSignal | None]]] = []
    for match in _SENTENCES.finditer(masked):
        sentence = match.group().strip()
        if _QUESTION.search(sentence) or _DISAVOWAL.search(sentence):
            continue
        clauses: list[tuple[str, ImportanceSignal | None]] = []
        hedged = False
        for raw_clause in _CLAUSES.split(sentence.rstrip("。.!！")):
            clause = _LEADING.sub("", raw_clause.strip())
            if hedged or _HEDGE.search(clause):
                # Blank the clause rather than drop it: the salience pass reads an empty
                # clause as "the cue rode on the previous fact", and a hedged clause must
                # not raise that earlier fact's importance either.
                hedged = True
                clauses.append(("", None))
                continue
            clauses.append((clause, extract_importance_signal(raw_clause)))
        sentences.append(clauses)
    return sentences


@dataclass(frozen=True, slots=True)
class RuleOutcome:
    """What the rule table decided about one clause.

    ``vetoed`` is not the same as ``claimed=False``. A veto means a frame did match and a
    guard then rejected the span it captured, so the clause is shaped like a fact but is
    not one. The distinction exists for :func:`unclaimed_clauses`: without it, handing
    guard-rejected clauses to a second strategy would convert a precision guard into a
    recall opportunity.
    """

    claimed: bool = False
    vetoed: bool = False
    predicate: str = ""
    value: str = ""


def _match_rule(clause: str) -> RuleOutcome:
    """The one rule a clause claims, or None when the table abstains.

    Guards reject the whole clause rather than falling through to the next predicate:
    a value that starts with an aspect marker or carries a second predication is not
    salvageable by trying a different frame.
    """
    for predicate, pattern in _RULES:
        candidate = pattern.fullmatch(clause)
        if candidate is None:
            continue
        value = candidate.group("value")
        if _DEPENDENT_VALUE.search(value) or _VALUE_HEAD.search(value):
            return RuleOutcome(vetoed=True)
        # The further-predication guard encodes "an object is a noun phrase". That is
        # right for 喜欢/养 and wrong for 作息/技能, where the value is a verb phrase and
        # 都/很 belong to it (我平时十二点以后都睡不着).
        if (
            predicate not in VERB_PHRASE_PREDICATES
            and _NOT_A_NOUN_PHRASE.search(value)
        ):
            # The span ran past the object into a new predication
            # (花种草都挺在行的, 狗叫豆豆). Storing it would keep a clause as
            # if it were a fact, so the clause abstains instead.
            return RuleOutcome(vetoed=True)
        if predicate in MULTI_VALUED_PREDICATES:
            value = _QUANTIFIER_HEAD.sub("", value).strip()
            if not value:
                return RuleOutcome(vetoed=True)
        if predicate == "name" and _NOT_A_NAME.search(value):
            return RuleOutcome(vetoed=True)
        # Stripped after every guard, so no guard ever judges a value a cleaner has
        # already edited. 作息 is exempt: its value is a verb phrase and carries its own
        # aspect tail (我平时十二点以后都睡不着).
        if predicate not in VERB_PHRASE_PREDICATES:
            value = _TRAILING_CHANGE_OF_STATE.sub("", value).strip()
            if not value:
                return RuleOutcome(vetoed=True)
        return RuleOutcome(claimed=True, predicate=predicate, value=value)
    return RuleOutcome()


def unclaimed_clauses(message: str) -> list[str]:
    """Clauses no frame matched at all -- not the ones a frame matched and rejected.

    This is the seam a semantic strategy reads. It exists so that strategy inherits
    the suppression guards above instead of re-deriving them -- a second copy of
    "is this something the user asserted" is a second place to get reported speech
    or a question wrong.

    Vetoed clauses are excluded deliberately. A veto means the sentence is *shaped*
    like a fact but the guards refused it (「我做了五年数据清洗」), so it is not material
    for a fuzzier second opinion either. And a clause whose residue is not a name-like
    object is dropped here rather than handed over, because 「我没有养猫」 matches no frame
    at all -- negation is invisible to the table -- yet its only possible object,
    没有养猫, states the absence of a fact. Screening it here means the semantic path
    never even receives the clause.
    """
    outcomes = [
        (clause, _match_rule(clause))
        for sentence in _claimable_sentences(message)
        for clause, _signal in sentence
        if clause
    ]
    return [
        clause
        for clause, outcome in outcomes
        if not outcome.claimed and not outcome.vetoed and residual_span(clause) is not None
    ]


# Every alternative is anchored. An earlier version wrote the habit and degree branches
# without ^, and because re.sub replaces the first match anywhere, the stripper removed
# degree adverbs from the MIDDLE of a residue -- deleting precisely the marker the
# predicate-free-object guard downstream looks for. 我家猫很可爱 came back as 家猫可爱 and
# passed. A cleaner that erases the evidence a guard checks is worse than no guard.
_FRAME_HEAD = re.compile(
    rf"^(?:我(?:自己|们)?(?:{alternation(_HABIT)})?(?:{alternation(_DEGREE)})?"
    rf"|(?:{alternation(_HABIT)})|(?:{alternation(_DEGREE)}))"
)
# What a residue may not look like. Mask characters are quote placeholders, so a residue
# made of them means the "object" is a quoted span the masking pass hid. A negation head
# (没有养猫, 不吃香菜) states the absence of a fact, which is not a fact of that predicate.
_NOT_A_RESIDUE = re.compile(r"[\x00]|^(?:没|没有|不|别|未|无|非|很|都|也|太)")
_TRAILING_ASPECT = re.compile(r"(?:了|过|着)$")
_NAMED_THING = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")
# A residue that opens with another person is not a fact about the user, whatever verb
# follows it. 我 only marks the clause as first-person; 「我女儿喜欢跳舞」 is about the
# daughter. This is the same error class the reported-speech guards already refuse, and
# it is the expensive direction: the companion would store someone else's preference as
# the user's own.
_THIRD_PARTY_HEAD = re.compile(
    "^(?:他|她|它|人家|"
    "(?:女儿|儿子|闺女|孩子|宝宝|婴儿|妈妈|爸爸|妈|爸|父亲|母亲|父母|爸妈|家人|家属|"
    "哥哥|姐姐|弟弟|妹妹|老婆|老公|妻子|丈夫|爱人|女朋友|男朋友|"
    "同事|朋友|队友|室友|客户|学生|老师|老板|领导|医生|律师))"
)


def residual_span(clause: str) -> str | None:
    """Strip subject and framing so a semantic strategy can compare like with like.

    ``我周末一般去跑步`` yields ``去跑步``. Returns None when nothing name-like survives:
    a residue that still carries a negation head, an aspect tail, the quote mask, a
    further predication, or no real characters at all is rejected for the same reason
    the rule table rejects it -- an embedding may pick a predicate, it must not license
    a clause as an object.
    """
    text = clause.strip()
    while True:
        stripped = _FRAME_HEAD.sub("", text, count=1).strip(" ，,、的")
        if stripped == text:
            break
        text = stripped
    text = _QUANTIFIER_HEAD.sub("", text).strip()
    text = _TRAILING_ASPECT.sub("", text)
    if len(text) < 2 or len(text) > 24:
        return None
    if _NOT_A_RESIDUE.search(text) or _NOT_A_NOUN_PHRASE.search(text):
        return None
    if _THIRD_PARTY_HEAD.search(text):
        return None
    if not _NAMED_THING.search(text):
        return None
    return text


def extract_user_assertions(message: str) -> list[dict[str, str | int]]:
    """Extract supported self-statements, retaining distinct preference objects.

    Quoted spans (including unclosed quotes) and Markdown quote blocks up to a
    blank line are ignored. Known fictional framing or an unquoted report/example
    after a colon suppresses the message. Other hypothetical, reported, uncertain
    or interrogative framing suppresses its sentence, including continuation
    lines. Only complete clauses match, so embedded self-statements are not mined
    for facts. Names and locations keep their last explicit value; multi-valued
    predicates deduplicate exact triples without replacing other objects.
    Results follow last-occurrence order.
    """
    assertions: dict[tuple[str, str], dict[str, str | int]] = {}
    # Hoisted to message scope. Per-sentence reset made 「我对花粉敏感。这事很重要。」 a
    # no-op while 「我对花粉敏感，这事很重要。」 worked -- and the two-period form is how
    # people actually type it (found by driving the real browser, not by a unit test).
    # Inheriting is still gated by importance_signal_refers_to_previous_fact(), so a plain
    # new fact sentence never picks up an earlier cue.
    sentence_keys: list[tuple[str, str]] = []
    pending_signal: ImportanceSignal | None = None
    for sentence in _claimable_sentences(message):
        produced_in_sentence = False
        for clause, signal in sentence:
            matched = _match_rule(clause)
            matched_fact = matched.claimed
            if matched.claimed:
                predicate, value = matched.predicate, matched.value
                key = (
                    predicate,
                    value if predicate in MULTI_VALUED_PREDICATES else "",
                )
                if predicate == "name_avoid":
                    previous_name = assertions.get(("name", ""))
                    if previous_name is not None and previous_name["object"] == value:
                        del assertions[("name", "")]
                assertion: dict[str, str | int] = {
                    "subject": "user",
                    "predicate": predicate,
                    "object": value,
                }
                fact_signal = signal or pending_signal
                if fact_signal is not None:
                    assertion["importance_level"] = int(fact_signal.level)
                    assertion["importance_basis"] = fact_signal.basis.value
                assertions.pop(key, None)
                assertions[key] = assertion
                sentence_keys.append(key)
                produced_in_sentence = True
                pending_signal = None
            if signal is not None and not matched_fact:
                if not clause and sentence_keys:
                    prior = assertions.get(sentence_keys[-1])
                    if prior is not None:
                        prior["importance_level"] = int(signal.level)
                        prior["importance_basis"] = signal.basis.value
                elif not clause:
                    pending_signal = signal
                elif sentence_keys and importance_signal_refers_to_previous_fact(clause):
                    prior = assertions.get(sentence_keys[-1])
                    if prior is not None:
                        prior["importance_level"] = int(signal.level)
                        prior["importance_basis"] = signal.basis.value
                    pending_signal = None
                else:
                    pending_signal = None
            elif not matched_fact:
                pending_signal = None
        if not produced_in_sentence:
            # Bound the reach to one sentence. Hoisting the tracking list to message
            # scope fixed 「我对花粉敏感。这事很重要。」 but also let a cue reach back
            # across unrelated chatter -- 「我是做平面设计的。今天挺忙的。下周有交付。
            # 这事很重要。」 raised the job fact three sentences on. A sentence that
            # asserts nothing closes the antecedent, so inheritance crosses one boundary
            # and no further: wrong importance is the expensive direction.
            sentence_keys.clear()
    return list(assertions.values())


def extract_user_retractions(message: str) -> list[dict[str, str]]:
    """Triples the user withdrew, naming the predicate each one retires.

    Runs through :func:`_claimable_sentences`, so a question, a hedge, a report, a joke or
    a quoted span withdraws nothing -- the withdrawal path inherits the fact path's guards
    instead of re-deriving them, which is how the interest bypass used to fail. Abstains
    when the object span fails the same noun-phrase and aspect guards the rule table uses.
    """
    withdrawn: dict[tuple[str, str], dict[str, str]] = {}
    for sentence in _claimable_sentences(message):
        for clause, _signal in sentence:
            if not clause:
                continue
            for predicate, frame in _WITHDRAWAL_FRAMES:
                matched = frame.fullmatch(clause)
                if matched is None:
                    continue
                value = matched.group("value")
                if _DEPENDENT_VALUE.search(value) or _VALUE_HEAD.search(value):
                    continue
                if _NOT_A_NOUN_PHRASE.search(value):
                    continue
                value = _QUANTIFIER_HEAD.sub("", value).strip()
                if not value:
                    continue
                withdrawn[(predicate, value)] = {
                    "subject": "user",
                    "predicate": predicate,
                    "object": value,
                }
    return list(withdrawn.values())


def _clean_span(value: str) -> str:
    value = _TRAILING_PUNCT.sub("", value.strip())
    value = re.sub(r"^(?:一下|一声)\s*", "", value)
    return value.strip()


def _due_at(when: str, now: datetime) -> str | None:
    day = now.astimezone(UTC).date()
    if when == "明天":
        day = day + timedelta(days=1)
    elif when == "后天":
        day = day + timedelta(days=2)
    elif when != "今晚":
        return None
    return datetime(day.year, day.month, day.day, 23, 59, 59, tzinfo=UTC).isoformat()


def _parse_intention(sentence: str, now: datetime) -> dict[str, str | None] | None:
    sentence = _INTENTION_LEADING.sub("", sentence.strip())
    cue = ""
    action = ""
    due: str | None = None
    matched = _CONTINUE_INTENTION.fullmatch(sentence)
    if matched:
        cue = _clean_span(matched.group("cue"))
        action = _clean_span(matched.group("action"))
    else:
        matched = _TIME_THEN_REMIND.fullmatch(sentence) or _REMIND_THEN_TIME.fullmatch(sentence)
        if matched:
            action = _clean_span(matched.group("action"))
            cue = action
            due = _due_at(matched.group("when"), now)
        else:
            matched = _NEXT_REMIND.fullmatch(sentence)
            if matched is None:
                return None
            action = _clean_span(matched.group("action"))
            cue = action
    if len(cue) < 2 or len(action) < 2:
        return None
    return {"cue": cue[:24], "action": action[:48], "due_at": due}


def extract_user_intentions(
    message: str, *, now: datetime | None = None
) -> list[dict[str, str | None]]:
    """Extract explicit reminder promises. Questions and reported speech abstain."""
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    else:
        moment = moment.astimezone(UTC)
    text = _mask_quotes(message.strip())
    if not text or _FICTION.search(text) or _OPEN_FRAME.search(text):
        return []
    found: dict[tuple[str, str], dict[str, str | None]] = {}
    for match in _SENTENCES.finditer(text):
        sentence = match.group().strip()
        if _QUESTION.search(sentence) or _NON_ASSERTION.search(sentence):
            continue
        parsed = _parse_intention(sentence.rstrip("。.!！"), moment)
        if parsed is None:
            continue
        found[(str(parsed["cue"]), str(parsed["action"]))] = parsed
    return list(found.values())
