"""Cue-table contract plus held-out coverage for stated importance (重视度).

``IMPORTANCE_CUES`` is the extension seam for salience extraction, so its
guarantees are asserted here directly rather than only through whatever
retrieval ranking happens to depend on them: recognizing a new phrasing must be
a new row in the table, not a new branch in the matcher, and a row added later
must inherit the table-wide rules (interrogative suppression, de-emphasis
suppression) that were written before it existed.

The polarity pairs below matter more than the positives. Reading a de-emphasis
as importance - or the reverse - is a wrong answer about what the user cares
about, which this project treats as more expensive than abstaining.

Every held-out form is absent from ``evals/memory_retrieval_cn_v1.json``, and
one test asserts that. A "held-out" form that is actually in the checked-in
dataset would prove nothing about overfitting, so the self-check is what makes
the rest of this file mean something. The three forms that *are* in the dataset
are kept separately, labelled as such, and used as regression guards.
"""

from __future__ import annotations

import inspect
import json
import re
from pathlib import Path

import pytest

from sora.cognition import salience
from sora.cognition.salience import (
    IMPORTANCE_CUES,
    ImportanceBasis,
    ImportanceCue,
    ImportanceLevel,
    ImportanceSignal,
    extract_importance_signal,
    importance_signal_refers_to_previous_fact,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
DATASET_PATH = REPO_ROOT / "evals" / "memory_retrieval_cn_v1.json"

IMPORTANT = (ImportanceLevel.IMPORTANT, ImportanceBasis.EXPLICIT_IMPORTANCE)
CRITICAL = (ImportanceLevel.CRITICAL, ImportanceBasis.EXPLICIT_BOUNDARY)
DEEMPHASIS = (ImportanceLevel.UNSPECIFIED, ImportanceBasis.EXPLICIT_DEEMPHASIS)

# The three declared cues, one per basis. These are the positive control on
# everything below: if they stop reading correctly, a wall of ``None``
# assertions would pass for the wrong reason.
DECLARED_CONTROLS = (
    ("这件事很重要", IMPORTANT),
    ("明确的底线", CRITICAL),
    ("这个不重要", DEEMPHASIS),
)

# Self-authored forms, each with the reading a person gives it. None of them
# appears in the dataset; see test_held_out_forms_are_absent_from_the_dataset.
HELD_OUT_IMPORTANCE = (
    ("这件事挺重要的", "挺 is a plain intensifier, same as 很"),
    ("这个对我蛮重要的", "蛮 is a plain intensifier, same as 很"),
    ("我很看重这件事", "看重 is a synonym of 重视"),
    ("这条一定要记下来", "an explicit ask to retain"),
    ("千万别忘了我对花生过敏", "an explicit ask to retain"),
    ("务必牢记这一点", "牢记 is 记住; 务必 is already a declared prefix"),
    ("这点相当关键", "关键 is 重要"),
    ("这个优先级最高", "top priority, stated"),
    ("对我来说这是大事", "大事 is matters a lot"),
    ("这点格外要紧", "要紧 is 重要"),
)

HELD_OUT_BOUNDARY = (
    ("这是我的底线", "the bottom line is stated as the user's own"),
    ("这是红线不能碰", "红线 is 底线"),
    ("绝对不可以这样", "a hard prohibition"),
    ("这是我的原则问题", "a matter of principle"),
)

HELD_OUT_DEEMPHASIS = (
    ("这个不用太在意", "do not bother retaining"),
    ("这条可以忽略", "ignore it"),
    ("别太当回事", "do not treat it as important"),
    ("没那么要紧", "要紧, negated"),
    ("这个随便啦", "whatever, i.e. no priority stated"),
)

# Stating no priority at all. A cue that fires here invents a stance the user
# never took.
HELD_OUT_NO_STANCE = (
    ("重要性待定", "bare 重要 with no stance"),
    ("重要的事后面再说", "bare 重要 with no stance"),
    ("我忘不了那天的事", "忘不了 is not the imperative 别忘"),
    ("这个我记得", "记得 is not 记住/记下来"),
    ("我记得要买牛奶", "记得 is not an ask to retain"),
    ("我要去记笔记", "记笔记 is not 记下来/记住"),
    ("随便你怎么说", "随便你 is not the dismissive 随便啦"),
    ("这件事无关紧要", "无关紧要 contains 紧要, not 要紧"),
    ("别误会我的意思", "别误会 is not 别忘"),
    ("底线思维要有", "idiomatic 底线思维, not a personal boundary"),
    ("这点很关键吗", "interrogative: asks, does not assert"),
    ("这很重要吗", "interrogative: asks, does not assert"),
    ("这个不重要吗", "interrogative de-emphasis: asks, does not assert"),
)

HELD_OUT_DOUBLE_NEGATION = (
    ("并非不重要", "double negation states nothing"),
    ("也不是完全不重要", "double negation with an adverb in the middle"),
    ("并不是不重视这件事", "regard-verb double negation: the user defends the fact"),
    ("也不是完全不看重", "regard-verb double negation with a filler"),
)

# In the dataset already, so not evidence about overfitting - kept as guards
# that widening the vocabulary did not start inferring salience from how strongly
# a preference is stated, which the module docstring puts out of scope.
DATASET_NO_SALIENCE = (
    ("我很喜欢茶", "preference strength is not salience"),
    ("我特别喜欢徒步！", "preference strength is not salience"),
    ("不是不重要", "declared double negation"),
)

# (adjective, affirmed form, negated form). The negated form must read as
# de-emphasis, never as importance.
POLARITY_PAIRS = (
    ("重要", "这事很重要", "这事并不重要"),
    ("要紧", "这点很要紧", "这点并不要紧"),
    ("关键", "这点很关键", "这点并不关键"),
    ("重视", "我很重视这件事", "我并不重视这件事"),
    ("看重", "我很看重这件事", "我并不看重这件事"),
)

LAST_CUE_WINS = (
    ("这事很重要，是我的底线", CRITICAL),
    ("这是我的底线，这事很重要", IMPORTANT),
)

ANAPHORIC_DEEMPHASIS = ("我并不特别重视", "我不再重视", "我并不看重")

# A descriptive report that the user remembered something is not an ask to retain
# it. Tracked rather than fixed: closing it needs a completive-aspect guard on
# 记住了, which is a different mechanism from every cue row in the table.
KNOWN_GAPS = ("我记住了",)

# Clause-scope operators: the cue inside is real, but it is somebody else's
# stance, a concession, or something the user is disputing - not the user's own
# stated priority. Each of these fired on the pre-change baseline too, so the
# gap was tracked rather than a regression; ``salience._CLAUSE_OPERATOR`` closes
# it and ``test_reported_speech_does_not_set_the_users_salience`` used to carry
# the strict xfail for the first entry.
HELD_OUT_CLAUSE_SCOPED = (
    ("他说这件事不重要", "reported speech"),
    ("她认为这事很重要", "reported speech"),
    ("别人都说这是红线", "reported consensus"),
    ("大家都觉得这事很关键", "reported consensus"),
    ("他不承认这是底线", "somebody else's denial"),
    ("我不同意这是底线", "disputed, not stated"),
    ("我不同意这是红线", "disputed, not stated"),
    ("我不认为这事很关键", "the judgement is withheld"),
    ("就算这事很重要我也不管", "concession: the priority is set aside"),
    ("即使很要紧也不能松口", "concession"),
    ("哪怕这是大事也得走流程", "concession"),
)

# An operator governs its own clause only. Without these the guard above could
# pass by discarding everything after the first operator it sees.
CLAUSE_OPERATOR_STOPS_AT_THE_DELIMITER = (
    ("就算明天下雨，这事很重要", IMPORTANT),
    ("他说得不对，这事很重要", IMPORTANT),
    ("我不同意你的看法，这是我的底线", CRITICAL),
    ("有人说这事不重要，但我觉得很重要", IMPORTANT),
)

# 我认为/我觉得 is the user's own stance, not reported speech. The operator row
# requires a third-person subject precisely so these keep firing.
FIRST_PERSON_STANCE_IS_NOT_REPORTED_SPEECH = (
    ("我认为这很重要", IMPORTANT),
    ("我觉得这是我的底线", CRITICAL),
)

# A-not-A reduplication asks, so it asserts nothing. Its second half is a literal
# 不 + cue, which the de-emphasis row would otherwise read as a stated
# de-emphasis - the same inversion, reached by a different route.
ALTERNATIVE_QUESTIONS = ("这事重不重要", "这点关不关键", "这算不算大事")
ALTERNATIVE_QUESTION_BESIDE_AN_ASSERTION = ("这事很重要，你重不重视", IMPORTANT)

# Priority nouns keep a hand-written affirmative side (是/算大事, but 重中之重),
# so they are pinned explicitly instead of derived from one template. The
# negations here are also the two survivors of the round-3 review's SF3: a
# negation prefix that is itself a verb phrase rather than a bare 不.
PRIORITY_NOUN_POLARITY = (
    ("这是大事", "这算不上大事", IMPORTANT, DEEMPHASIS),
    ("这事是重中之重", "这事谈不上重中之重", IMPORTANT, DEEMPHASIS),
)

# (family attribute, affirmed template, negated template, affirmed reading,
# negated reading). Both polarities come from the same declared tuple, so a word
# added to a family is checked in both directions without editing this table.
# That is the drift this replaces: while the two sides were separate literals,
# widening one left the other behind and "这不是红线" read as CRITICAL.
FAMILY_POLARITY = (
    ("_IMPORTANCE_ADJECTIVES", "这事很{w}", "这事并不{w}", IMPORTANT, DEEMPHASIS),
    ("_REGARD_VERBS", "我很{w}这件事", "我并不{w}这件事", IMPORTANT, DEEMPHASIS),
    ("_BOUNDARY_NOUNS", "这是我的{w}", "这不是我的{w}", CRITICAL, DEEMPHASIS),
    ("_RETENTION_BARE", "务必{w}这一点", "不必{w}这一点", IMPORTANT, DEEMPHASIS),
    ("_RETENTION_FRAMED", "一定要{w}", "不用{w}", IMPORTANT, DEEMPHASIS),
)

# Three retention words are already negative imperatives ("别忘" = do not
# forget), so negating them mechanically yields a sentence nobody writes. They
# are covered by their positive form and by the bare-word fence instead. A new
# family member is NOT in this set, so it gets tested and fails loudly until
# whoever added it decides which side of the polarity it belongs on.
SELF_NEGATING = frozenset({"别忘", "不要忘", "请勿忘记"})

# Families whose bare members state no stance, so a bare occurrence must match
# nothing. Retention families are absent on purpose - a bare 记住 IS an
# instruction ("记住这个梗") - and so is _PRIORITY_NOUNS, because 重中之重 is an
# idiom that states a priority by itself. Those two asymmetries are pinned by
# their own tests below rather than being left implicit in an exclusion list.
NO_BARE_STANCE_FAMILIES = (
    "_IMPORTANCE_ADJECTIVES",
    "_REGARD_VERBS",
    "_BOUNDARY_NOUNS",
)
DEEMPHASIS_FREE_FAMILIES = NO_BARE_STANCE_FAMILIES + ("_PRIORITY_NOUNS",)


def reading(text: str) -> tuple[ImportanceLevel, ImportanceBasis] | None:
    signal = extract_importance_signal(text)
    return None if signal is None else (signal.level, signal.basis)


def _cue(
    name: str, pattern: str, signal: tuple[ImportanceLevel, ImportanceBasis]
) -> ImportanceCue:
    return ImportanceCue(
        name=name,
        pattern=re.compile(pattern),
        signal=ImportanceSignal(level=signal[0], basis=signal[1]),
    )


@pytest.mark.parametrize(("text", "expected"), DECLARED_CONTROLS)
def test_declared_cues_read_correctly(text: str, expected: object) -> None:
    """Positive control for every abstention asserted in this file."""

    assert reading(text) == expected


@pytest.mark.parametrize(("text", "why"), HELD_OUT_IMPORTANCE)
def test_held_out_importance_forms(text: str, why: str) -> None:
    assert reading(text) == IMPORTANT, why


@pytest.mark.parametrize(("text", "why"), HELD_OUT_BOUNDARY)
def test_held_out_boundary_forms(text: str, why: str) -> None:
    assert reading(text) == CRITICAL, why


@pytest.mark.parametrize(("text", "why"), HELD_OUT_DEEMPHASIS)
def test_held_out_deemphasis_forms(text: str, why: str) -> None:
    assert reading(text) == DEEMPHASIS, why


@pytest.mark.parametrize(
    "text",
    [t for t, _ in HELD_OUT_NO_STANCE]
    + [t for t, _ in HELD_OUT_DOUBLE_NEGATION]
    + [t for t, _ in DATASET_NO_SALIENCE],
)
def test_forms_that_state_no_priority_abstain(text: str) -> None:
    assert reading("这件事很重要") == IMPORTANT
    assert reading(text) is None


@pytest.mark.parametrize(("text", "expected"), LAST_CUE_WINS)
def test_the_last_cue_in_the_text_wins(text: str, expected: object) -> None:
    """A clause may state a priority and then retract or raise it."""

    assert reading(text) == expected


@pytest.mark.parametrize("adjective", salience._IMPORTANCE_ADJECTIVES)
@pytest.mark.parametrize("head", salience._NEGATION_HEADS)
def test_every_negation_head_doubles_with_every_adjective(
    head: str, adjective: str
) -> None:
    """A double negation states nothing, for any combination of the two families.

    Derived from both source tuples because the guard used to carry its own
    five-item copy of the heads and three adjectives inline. 未必不重要 /
    算不上不重要 / 没那么不要紧 were then read as a stated retraction, which demotes a
    fact the user had just defended - the expensive direction, not a miss.
    """

    assert reading(f"{head}不{adjective}") is None, (head, adjective)


@pytest.mark.parametrize("adjective", salience._IMPORTANCE_ADJECTIVES)
def test_a_single_negation_is_not_read_as_a_double_one(adjective: str) -> None:
    """Positive control on the group above, in the other direction.

    Without it, a guard that abstained on anything containing a negation head would
    pass every double-negation assertion. Note what is *not* asserted here:
    "未必很重要" is deliberately not a control, because it really is a single negation
    that de-emphasises - "not necessarily important" - and reading it as a stated
    retraction is correct, so a first draft of this test that used it as a positive
    assertion was testing the wrong sentence, not the wrong code.
    """

    assert reading(f"并不{adjective}") == DEEMPHASIS, adjective


@pytest.mark.parametrize("verb", salience._REGARD_VERBS)
@pytest.mark.parametrize("head", salience._NEGATION_HEADS)
def test_every_negation_head_doubles_with_every_regard_verb(
    head: str, verb: str
) -> None:
    """The guard covers both negatable families, or one side drifts again.

    Derived from both source tuples like the adjective version: the guard used
    to end in the adjectives only, so 并不是不重视 read as a stated retraction
    while 并不是不重要 abstained -- a user defending a fact got it demoted,
    the expensive direction, one family over (E5).
    """

    assert reading(f"{head}不{verb}") is None, (head, verb)


@pytest.mark.parametrize("verb", salience._REGARD_VERBS)
def test_a_single_negation_of_a_regard_verb_is_not_read_as_a_double_one(
    verb: str,
) -> None:
    """Positive control on the regard-verb group, in the other direction.

    Without it, a guard that abstained on any negation head plus a family word
    would pass every double-negation assertion while deleting real retractions.
    """

    assert reading(f"并不{verb}") == DEEMPHASIS, verb


def test_a_negation_head_elsewhere_does_not_suppress_a_later_assertion() -> None:
    """The double-negation guard is a clause-level abstention, not a sentence ban."""

    assert reading("这并不难，但这很重要") == IMPORTANT


@pytest.mark.parametrize("adjective", salience._IMPORTANCE_ADJECTIVES)
@pytest.mark.parametrize("adverb", salience._INTENSITY.split("|"))
def test_one_intensity_adverb_covers_every_adjective(
    adverb: str, adjective: str
) -> None:
    """Both lists are declared once, so every pair has to work.

    Parametrized off the source constants: adding an adverb or an adjective
    widens this test automatically instead of leaving the new one unchecked.
    """

    assert reading(f"这事{adverb}{adjective}") == IMPORTANT


def test_the_negation_heads_still_cover_the_heads_that_were_missed() -> None:
    """A subset pin, because the derived test above cannot catch a deletion.

    ``test_every_negation_head_doubles_with_every_adjective`` is parametrized off
    ``_NEGATION_HEADS``, so dropping a head drops its test case too and the suite
    stays green over the exact regression that caused this round. These four are the
    heads the old guard did not know about.
    """

    assert {"未必", "不见得", "算不上", "没那么"} <= set(salience._NEGATION_HEADS)
    assert "不" in salience._NEGATION_HEADS


def test_the_double_negation_guard_covers_both_negatable_families() -> None:
    """Fixed floor pins, because the derived tests shrink with their families.

    Dropping a verb from ``_REGARD_VERBS`` would drop its derived guard cases
    too and the suite would stay green over exactly that regression (the M15
    lesson). These pins are hand-listed on purpose. 不得不重视 also records the
    附带 direction fix: "have to value" is not a demotion, so it abstains now;
    nothing pinned the old (inverted) reading.
    """

    assert {"重视", "看重"} <= set(salience._REGARD_VERBS)
    for text in (
        "并不是不重视这件事",
        "也未必不看重",
        "算不上不重视",
        "也不是完全不看重",
        "不得不重视",
    ):
        assert reading(text) is None, text


def test_the_polarity_pairs_cover_every_negatable_word() -> None:
    """POLARITY_PAIRS cannot fall behind the families it is derived from.

    Replaces a check against a hand-written pattern literal. That literal was
    deleted when the two polarities started being built from one declared tuple,
    and a source-substring assertion on a value assembled by a helper is fragile
    anyway: the runtime string need not appear contiguously in the file.
    """

    assert {word for word, _, _ in POLARITY_PAIRS} == set(
        salience._IMPORTANCE_ADJECTIVES + salience._REGARD_VERBS
    )


@pytest.mark.parametrize(
    ("attr", "affirmed", "negated", "want_affirmed", "want_negated"),
    FAMILY_POLARITY,
)
def test_every_family_word_keeps_its_polarity_in_both_directions(
    attr: str,
    affirmed: str,
    negated: str,
    want_affirmed: object,
    want_negated: object,
) -> None:
    """A word added to a family is added to both polarities, or this fails.

    While the affirmative cue and its negation were separate literals kept in
    step by a comment, the comment was the only thing preventing the drift - and
    it drifted, so "这不是红线" and "不用记下来" read as CRITICAL and IMPORTANT.
    """

    words = getattr(salience, attr)
    assert words, attr
    for word in words:
        assert reading(affirmed.format(w=word)) == want_affirmed, word
        if word in SELF_NEGATING:
            continue
        assert reading(negated.format(w=word)) == want_negated, word


def test_the_self_negating_exclusion_names_real_family_members() -> None:
    """The skip list above must not outlive the words it skips."""

    assert SELF_NEGATING
    assert SELF_NEGATING <= set(salience._RETENTION_BARE)


@pytest.mark.parametrize(
    "word", salience._RETENTION_BARE + salience._RETENTION_FRAMED
)
@pytest.mark.parametrize("adverb", salience._RETENTION_ADVERBS)
def test_an_adverb_between_the_negation_and_the_retention_word_keeps_the_polarity(
    word: str, adverb: str
) -> None:
    """The adverb slot is part of the polarity, not a nicety.

    Derived over both retention families and the declared adverb list because the
    family restructure gave the slot to the framed branch only, and
    "这不用特别记住" then read as a priority the user had just retracted. The
    affirmative side is deliberately not asserted here: no adverb slot has ever
    existed between 一定要 and the retention word, so a positive form with an
    inserted adverb is not a case this module claims to read.
    """

    if word in SELF_NEGATING:
        pytest.skip("already a negative imperative; negating it is ungrammatical")
    assert reading(f"这不用{word}") == DEEMPHASIS, word
    assert reading(f"这不用{adverb}{word}") == DEEMPHASIS, (word, adverb)


def test_the_retention_adverb_slot_is_a_floor_not_only_a_derivation() -> None:
    """Fixed list, not derived: shrinking the source table must not shrink this.

    ``test_an_adverb_between_the_negation_and_the_retention_word_keeps_the_polarity``
    is parametrized off ``_RETENTION_ADVERBS``, so narrowing that tuple deletes the
    corresponding cases and stays green over the regression - which is exactly how
    "这不用特别记住" went unnoticed in the first place, since the slot was written
    for the framed branch alone. ``_INTENSITY`` gets away with a purely derived
    parametrization because the held-out groups name individual adverbs
    independently; the adverb slot had no such pin until this test.
    """

    for adverb in ("", "特别", "太", "那么"):
        assert reading(f"这不用{adverb}记住") == DEEMPHASIS, adverb
        assert reading(f"这不用{adverb}记下来") == DEEMPHASIS, adverb


def test_the_anaphoric_heads_still_cover_the_short_forms() -> None:
    """A subset pin, because the derived test cannot catch a deletion.

    ``test_every_declared_anaphoric_head_inherits_the_previous_fact`` is
    parametrized off ``_ANAPHORIC_HEADS``, so removing a head removes its test
    case too and the suite stays green over a silent regression. This asserts the
    heads that are known to matter are present without blocking a new one.
    """

    assert {"这件事", "这事", "它"} <= set(salience._ANAPHORIC_HEADS)


@pytest.mark.parametrize(
    ("affirmed", "negated", "want_affirmed", "want_negated"), PRIORITY_NOUN_POLARITY
)
def test_priority_nouns_keep_their_polarity(
    affirmed: str, negated: str, want_affirmed: object, want_negated: object
) -> None:
    """The two priority nouns take different frames, so they are pinned by hand.

    The negations are also the round-3 review's SF3 survivors: 算不上 and 谈不上
    are verb-phrase negations, not a bare 不, and a negation prefix built only
    from 不-forms misses them.
    """

    assert reading(affirmed) == want_affirmed
    assert reading(negated) == want_negated


@pytest.mark.parametrize(
    ("adjective", "affirmed", "negated"), POLARITY_PAIRS
)
def test_every_adjective_keeps_its_polarity(
    adjective: str, affirmed: str, negated: str
) -> None:
    """An adjective added to one cue must be added to its negation too.

    Getting this wrong inverts what the user said, which is the expensive
    direction: a fact the user de-emphasized gets ranked up, or one they
    insisted on gets ranked down.
    """

    assert reading(affirmed) == IMPORTANT, adjective
    assert reading(negated) == DEEMPHASIS, adjective


@pytest.mark.parametrize("text", ANAPHORIC_DEEMPHASIS)
def test_objectless_deemphasis_can_inherit_the_previous_fact(text: str) -> None:
    assert importance_signal_refers_to_previous_fact(text) is True


@pytest.mark.parametrize("text", ["我不再重视工作", "我很看重这件事"])
def test_a_named_object_does_not_inherit_the_previous_fact(text: str) -> None:
    assert importance_signal_refers_to_previous_fact(text) is False


@pytest.mark.parametrize("head", salience._ANAPHORIC_HEADS)
def test_every_declared_anaphoric_head_inherits_the_previous_fact(head: str) -> None:
    """Derived from the source table, so a head added there is checked here.

    ``encoding`` discards the signal outright when this returns False, so a head
    the prefix pattern does not accept loses the ranking silently rather than
    reading it more conservatively: "这事很重要" was dropped while the longer
    "这件事很重要" was honoured.
    """

    text = f"{head}很重要"
    assert reading(text) == IMPORTANT, text
    assert importance_signal_refers_to_previous_fact(text) is True, text


@pytest.mark.parametrize(("text", "why"), HELD_OUT_CLAUSE_SCOPED)
def test_reported_speech_does_not_set_the_users_salience(text: str, why: str) -> None:
    """A clause-scope operator makes the cue somebody else's, not the user's.

    The positive control comes first: without it, a guard that suppressed every
    cue in the language would pass this whole group.
    """

    assert reading("这件事很重要") == IMPORTANT
    assert reading(text) is None, why


@pytest.mark.parametrize(
    ("text", "expected"), CLAUSE_OPERATOR_STOPS_AT_THE_DELIMITER
)
def test_a_clause_operator_does_not_reach_past_the_delimiter(
    text: str, expected: object
) -> None:
    """The operator governs its own clause, not the rest of the sentence.

    Without this the group above could pass by discarding everything after the
    first operator it sees, which would lose the user's own assertion in the
    clause that follows.
    """

    assert reading(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"), FIRST_PERSON_STANCE_IS_NOT_REPORTED_SPEECH
)
def test_the_users_own_judgement_is_not_treated_as_reported_speech(
    text: str, expected: object
) -> None:
    """我认为/我觉得 is the user speaking, so the operator row needs a third
    person subject rather than a bare 说/觉得/认为."""

    assert reading(text) == expected


@pytest.mark.parametrize("text", ALTERNATIVE_QUESTIONS)
def test_an_a_not_a_question_asserts_nothing(text: str) -> None:
    """The second half of a reduplication is a literal 不 + cue."""

    assert reading("这件事很重要") == IMPORTANT
    assert reading(text) is None


def test_an_a_not_a_question_beside_an_assertion_keeps_the_assertion() -> None:
    text, expected = ALTERNATIVE_QUESTION_BESIDE_AN_ASSERTION
    assert reading(text) == expected


def test_a_completed_act_of_remembering_is_not_an_instruction() -> None:
    """Perfective 了 reports completion; it does not ask for retention.

    "我记住了" says the user has already taken something in. Reading it as a cue
    stored a fact about the past as a standing priority -- the expensive
    direction. Closed by the aspect guard in `_RETENTION_PERFECTIVE`; this was
    `xfail(strict=True)` until that existed.

    The rows below are the other half: the guard must not swallow real
    instructions. `别忘` is already imperative and its 了 belongs to 忘了, so
    "千万别忘了我对花生过敏" must keep reading as a cue -- the first version of the
    guard guarded the whole family and silently dropped it, which the held-out
    suite caught.
    """
    assert reading("我记住了") is None
    assert reading("记住了") is None

    # Still instructions: the aspect particle is absent, or it belongs to a verb
    # that was already imperative.
    assert reading("记住这件事") is not None
    assert reading("请记住这个") is not None
    assert reading("千万别忘了我对花生过敏") is not None
    assert reading("别忘了我对花生过敏") is not None
    assert reading("牢记这件事") is not None


@pytest.mark.parametrize("attr", DEEMPHASIS_FREE_FAMILIES)
def test_no_bare_family_word_reads_as_a_deemphasis(attr: str) -> None:
    """Regression fence on an alternation-precedence bug.

    ``|`` binds loosest, so a builder that returned a bare ``a|b`` and got
    interpolated after ``不`` produced ``不a`` OR ``b`` - which turned every bare
    要紧 and 关键 in the language into a de-emphasis cue. Those spans then
    suppressed the affirmative cues, so the visible symptom was lost importance
    readings rather than spurious ones. A name check on the builder cannot catch
    a regression here; matching the family words directly can.
    """

    words = getattr(salience, attr)
    assert words, attr
    for word in words:
        assert salience._DEEMPHASIS_CUE.search(word) is None, word


@pytest.mark.parametrize("attr", NO_BARE_STANCE_FAMILIES)
def test_a_bare_stance_word_on_its_own_asserts_nothing(attr: str) -> None:
    """A bare adjective, regard verb or boundary noun states no stance."""

    for word in getattr(salience, attr):
        assert reading(word) is None, word


@pytest.mark.parametrize("word", salience._RETENTION_BARE)
def test_a_bare_retention_word_is_an_instruction(word: str) -> None:
    """Positive control on the two abstention groups above.

    Retention words are excluded from them because a bare one really does ask for
    retention. If this stops firing, those exclusions are hiding a dead table
    rather than a deliberate asymmetry.
    """

    assert reading(word) == IMPORTANT


def test_a_bare_priority_idiom_states_a_priority() -> None:
    """The other deliberate exclusion from the bare-word abstention group."""

    assert reading("重中之重") == IMPORTANT
    assert reading("大事") is None


def test_an_empty_cue_table_asserts_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The matcher holds no vocabulary of its own.

    ``test_the_matcher_reads_only_the_cue_table`` checks that pattern *names* are
    not referenced, which an inline hard-coded regex passes while still firing.
    Emptying the table is behavioural: anything left is not coming from a
    declared row, so "a new phrasing is a new row" would be false.
    """

    monkeypatch.setattr(salience, "IMPORTANCE_CUES", ())

    for text, _ in DECLARED_CONTROLS:
        assert reading(text) is None, text
        assert importance_signal_refers_to_previous_fact(text) is False, text


def test_the_ranked_cue_is_chosen_by_span_start_not_span_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Last-cue-wins ranks on where a cue starts.

    The synthetic row spans the whole clause, so it starts before and ends after
    the real cue inside it: start-order and end-order disagree, and only one of
    them can pass. Ranking on the end would let a wider row added later silently
    take over from the cue it contains.
    """

    monkeypatch.setattr(
        salience,
        "IMPORTANCE_CUES",
        (*IMPORTANCE_CUES, _cue("synthetic_wide", r"前很重要后", CRITICAL)),
    )

    spans = [
        (start, end) for start, end, _ in salience._importance_matches("前很重要后")
    ]
    # Control: the synthetic row is live, so the assertion below is a ranking
    # decision and not the row failing to match at all.
    assert (0, 5) in spans, spans
    assert reading("前很重要后") == IMPORTANT


def test_the_matcher_reads_only_the_cue_table() -> None:
    """No cue pattern may be referenced inside the matcher itself.

    This is the fence behind "a new phrasing is a new row": a hard-coded branch
    would let the table and the matcher disagree, and the disagreement would be
    invisible until a row was added.
    """

    source = inspect.getsource(salience._importance_matches)
    for name in ("_BOUNDARY_CUE", "_IMPORTANCE_CUE", "_DEEMPHASIS_CUE"):
        assert name not in source


def test_a_new_cue_row_is_honoured_without_editing_the_matcher(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        salience,
        "IMPORTANCE_CUES",
        (*IMPORTANCE_CUES, _cue("synthetic", r"顶格", IMPORTANT)),
    )

    assert reading("这条顶格") == IMPORTANT


def test_a_new_cue_row_inherits_interrogative_suppression(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The table-wide rules predate any row, so a new row must inherit them."""

    monkeypatch.setattr(
        salience,
        "IMPORTANCE_CUES",
        (*IMPORTANCE_CUES, _cue("synthetic", r"顶格", IMPORTANT)),
    )

    assert reading("这条顶格") == IMPORTANT
    assert reading("这条顶格吗") is None
    assert reading("这条顶格呢") is None


def test_a_second_deemphasis_row_also_suppresses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Suppression keys off the row's basis, not off one privileged pattern.

    A matcher that only scanned the first de-emphasis row would make "add a
    row" false for exactly the rows an extension is most likely to add.
    """

    monkeypatch.setattr(
        salience,
        "IMPORTANCE_CUES",
        (
            *IMPORTANCE_CUES,
            _cue("synthetic_nested", r"挂怀", IMPORTANT),
            _cue("synthetic_deemphasis", r"不必挂怀", DEEMPHASIS),
        ),
    )

    # Control: the nested importance row is live, so the first assertion is not
    # passing merely because nothing fires at all.
    assert reading("这事很挂怀") == IMPORTANT
    assert reading("这事不必挂怀") == DEEMPHASIS


def test_held_out_forms_are_absent_from_the_dataset() -> None:
    """The anti-overfit claim needs these forms to actually be new."""

    payload = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    raw = DATASET_PATH.read_text(encoding="utf-8")

    # Positive control on the control: an empty intersection against an empty or
    # truncated dataset would pass for the wrong reason.
    assert payload["dataset_id"] == "sora-memory-retrieval-cn-v1"
    contract = payload["salience_contract"]
    assert contract["version"] == 3
    assert len(contract["extraction_cases"]) == 11
    assert len(contract["scenarios"]) == 12
    assert len(contract["scale_cases"]) == 1

    held_out = [
        text
        for group in (
            HELD_OUT_IMPORTANCE,
            HELD_OUT_BOUNDARY,
            HELD_OUT_DEEMPHASIS,
            HELD_OUT_NO_STANCE,
            HELD_OUT_DOUBLE_NEGATION,
            HELD_OUT_CLAUSE_SCOPED,
            CLAUSE_OPERATOR_STOPS_AT_THE_DELIMITER,
            FIRST_PERSON_STANCE_IS_NOT_REPORTED_SPEECH,
        )
        for text, _ in group
    ]
    held_out += [form for pair in PRIORITY_NOUN_POLARITY for form in pair[:2]]
    held_out += [*ALTERNATIVE_QUESTIONS, ALTERNATIVE_QUESTION_BESIDE_AN_ASSERTION[0]]
    held_out += [*KNOWN_GAPS]

    # The anaphoric forms are derived from a source table, so one of them can
    # land on a dataset case. Naming the overlap keeps the split honest instead
    # of quietly filtering out whatever the dataset happens to contain.
    anaphoric = [f"{head}很重要" for head in salience._ANAPHORIC_HEADS]
    overlap = [text for text in anaphoric if text in raw]
    assert overlap == ["这很重要"], overlap
    held_out += [text for text in anaphoric if text not in raw]

    assert len(set(held_out)) == len(held_out) == 69
    leaked = sorted(form for form in held_out if form in raw)
    assert not leaked, leaked

    # And the forms claimed to be dataset cases really are, so the split above
    # is not just a convenient way to dodge the check.
    for text, _ in DATASET_NO_SALIENCE:
        assert text.rstrip("！。？") in raw, text

    # The round-5 groups are held-out under the same claim, so they are checked the
    # same way. Leaving them out would quietly shrink the anti-overfit fence to the
    # groups written before it existed.
    for text, *_ in REVIEW_ROUND5_RECOVERED:
        assert text not in raw, text
    for text in REVIEW_ROUND5_REPORTED_SPEECH_GAPS:
        assert text not in raw, text


# Round-5 independent review: the clause-operator guard, as first written, killed
# readings the baseline had. Every row below was measured against
# ``salience.py.pristine`` and fired correctly before the guard existed. They are
# misses rather than inversions, but they are losses this repo caused, so each is
# pinned. The last column names the rule that releases the cue.
REVIEW_ROUND5_RECOVERED = (
    ("我就算熬夜也要记住这件事", IMPORTANT, "cue follows the correlative 也"),
    ("这件事我就算死了也要牢记", IMPORTANT, "cue follows the correlative 也"),
    ("即使没人支持 我也觉得这很要紧", IMPORTANT, "cue follows the correlative 也"),
    ("哪怕只有一次 这件事也要记住", IMPORTANT, "cue follows the correlative 也"),
    ("即使很要紧也不能松口", None, "cue is the conceded half, before 也"),
    ("就算这事很重要我也不管", None, "cue is the conceded half, before 也"),
    ("它说明这件事真的很重要", IMPORTANT, "它说明 is not 它 + 说"),
    ("它说明这就是我的底线", CRITICAL, "它说明 is not 它 + 说"),
    ("它很重要", IMPORTANT, "它 is an anaphoric head, not a reporter subject"),
    ("我不同意这个方案但这很重要", IMPORTANT, "adversative 但 ends the reach"),
    ("我不认为有问题但这很重要", IMPORTANT, "adversative 但 ends the reach"),
    ("这个就算我的底线", CRITICAL, "就算 abutting the cue is 就 + 算是"),
    ("就算你不同意、这件事也很要紧", IMPORTANT, "、 is a clause delimiter"),
    ("就算没人懂——这件事也很关键", IMPORTANT, "the dash is a clause delimiter"),
    ("就算你不接受：这是我的底线", CRITICAL, "： is a clause delimiter"),
    ("他说 这件事很重要", None, "a space is deliberately NOT a delimiter"),
)

# Reported speech whose subject is a proper name. These fired before the guard too,
# so it was a pre-existing gap in the *expensive* direction: somebody else's
# priority stored as the user's. A closed noun list cannot cover names, so the
# fix recognises the *frame* (a name-like token before a reporting verb) rather
# than the vocabulary -- see `_CLAUSE_OPERATORS["named_reporter"]` in salience.py.
#
# These were `xfail(strict=True)` until that row existed; the marker's own reason
# said "removing this marker is part of that change".
REVIEW_ROUND5_REPORTED_SPEECH_GAPS = ("张三说这个很重要", "赵五觉得这事很关键")


@pytest.mark.parametrize(("text", "expected", "why"), REVIEW_ROUND5_RECOVERED)
def test_the_clause_guard_releases_cues_it_should(
    text: str, expected: object, why: str
) -> None:
    """Positive control first: a guard that simply stopped suppressing anything
    would pass every row in this group."""

    assert reading("他说这件事不重要") is None
    assert reading(text) == expected, why


@pytest.mark.parametrize("text", REVIEW_ROUND5_REPORTED_SPEECH_GAPS)
def test_a_named_third_party_does_not_set_the_users_salience(text: str) -> None:
    """A proper-name speaker must not make their priority the user's.

    The named-reporter row is a 2-4 CJK wildcard before a reporting verb, which
    is the kind of rule that can silently swallow the *user's* own claims -- the
    opposite and worse failure. So this test carries both directions: the rows
    below must stay readable as the user's priority.
    """
    assert reading(text) is None

    # Negative controls: the user speaking must still register. The first attempt
    # at this row used a leading lookahead instead of excluding 我 from the token,
    # and the wildcard simply shifted one character right -- "我也觉得这很重要"
    # matched as 我[也觉]得 and was suppressed. These three rows are what caught
    # that, and they stay here so the next edit to the row is measured too.
    assert reading("我也觉得这很重要") is not None
    assert reading("对我来说这是大事") is not None
    assert reading("我说这个很重要") is not None


@pytest.mark.parametrize(
    "subject",
    ["我妈", "爸爸", "老师", "领导", "同事", "朋友", "专家", "据说", "听说", "人家说"],
)
def test_reported_and_impersonal_speech_is_not_the_users_priority(
    subject: str,
) -> None:
    """Relation and title nouns are enumerable, so they are covered explicitly."""

    assert reading("这件事很重要") == IMPORTANT
    assert reading(f"{subject}说这件事很重要") is None, subject


def test_clause_scope_intervals_merge_rather_than_scan_per_operator() -> None:
    """Structural fence on the guard's cost, with no millisecond assertion.

    The first two shapes were quadratic: looping every operator per cue, then
    searching forward for the next scope break per operator - O(n) whenever no break
    remains in the text. 30k repetitions of 就算 took 36 s on user-controlled input.
    Collecting all break positions once and merging intervals makes the pass linear,
    so a text with no scope break at all collapses to one interval instead of one per
    operator. Asserting the shape, not the time, because AGENTS.md forbids absolute
    millisecond assertions in performance tests.
    """

    intervals = salience._clause_scope_intervals("就算" * 2000)
    assert len(intervals) == 1, intervals
    start, end = intervals[0]
    # 3, not 2: with no correlative 也 anywhere in the text, each operator's own
    # frame exemption drops the abutting position, and the merge keeps the earliest.
    assert start == 3 and end == 4001, (start, end)


def test_the_named_reporter_row_costs_one_pass_not_a_rescan() -> None:
    """Structural fence on the new row's cost, again with no millisecond assertion.

    `named_reporter` is a 2-4 CJK wildcard before a reporting verb, which is the
    shape that backtracks. It is folded into the single `_CLAUSE_OPERATOR`
    alternation, so it is matched inside the one `finditer` pass the module
    already makes -- not as an extra scan per cue.

    Measured (A/B, same process, 2026-10-17): on 30k CJK with no reporting verb
    the whole extraction goes 16.6 ms -> 35.5 ms, and on 5k named reporters it is
    the reading that changes (the fix), not the cost class. Both stay in tens of
    milliseconds, nowhere near the 36 s incident.

    This asserts the *shape*: one alternation containing the row, and the row
    still anchored to a reporting verb rather than matching bare names.
    """

    operators = {op.name: op for op in salience._CLAUSE_OPERATORS}
    assert "named_reporter" in operators, "the row was removed; the gap reopens"
    # One combined pattern, so the cost is one pass: every operator appears in it.
    for name in operators:
        assert f"?P<{name}>" in salience._CLAUSE_OPERATOR.pattern, name

    row = operators["named_reporter"].pattern
    # A name alone is not a speaker frame: it must be followed by a verb.
    assert row.search("张三") is None, "a bare name must not suppress a cue"
    assert row.search("张三说") is not None
    # And the user is excluded from the name token at every position, not just
    # the first -- the leading-lookahead version matched 我[也觉]得.
    assert row.search("我也觉得") is None
    assert row.search("对我来说") is None
