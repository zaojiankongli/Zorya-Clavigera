"""Regression cases for the bounded C1 user-assertion templates."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from sora.cognition.encoding import extract_user_assertions, extract_user_intentions


def _assertions(*facts: tuple[str, str]) -> list[dict[str, str]]:
    return [
        {"subject": "user", "predicate": predicate, "object": value} for predicate, value in facts
    ]


@pytest.mark.parametrize(
    ("message", "facts"),
    [
        ("你好，我叫阿策，我喜欢猫。", [("name", "阿策"), ("likes", "猫")]),
        ("我的名字是小策", [("name", "小策")]),
        ("我的姓名叫阿策", [("name", "阿策")]),
        ("我的昵称是小策", [("name", "小策")]),
        ("我叫作小策", [("name", "小策")]),
        ("请叫我小策", [("name", "小策")]),
        ("你可以叫我小策", [("name", "小策")]),
        ("请称呼我小策", [("name", "小策")]),
        ("我叫 Alex", [("name", "Alex")]),
        ("我很喜欢咖啡", [("likes", "咖啡")]),
        ("我也非常喜欢茶", [("likes", "茶")]),
        ("我爱音乐", [("likes", "音乐")]),
        ("我养了金鱼", [("has_pet", "金鱼")]),
        ("我家里养猫", [("has_pet", "猫")]),
        (
            "我养了金鱼，我也养猫。",
            [("has_pet", "金鱼"), ("has_pet", "猫")],
        ),
        ("我不喜欢咖啡", [("dislikes", "咖啡")]),
        ("我讨厌噪音", [("dislikes", "噪音")]),
        ("我不再喜欢咖啡", [("dislikes", "咖啡")]),
        ("我不再喜欢咖啡了。", [("dislikes", "咖啡")]),
        ("我不喜欢咖啡了。", [("dislikes", "咖啡")]),
        ("我喜欢咖啡了", [("likes", "咖啡")]),
        ("我养猫了", [("has_pet", "猫")]),
        (
            "我不再喜欢咖啡了，但我喜欢茶，我不喜欢噪音。",
            [("dislikes", "咖啡"), ("likes", "茶"), ("dislikes", "噪音")],
        ),
        ("我住在上海", [("lives_in", "上海")]),
        ("我住北京", [("lives_in", "北京")]),
        ("  我喜欢茶。\n我不喜欢咖啡！  ", [("likes", "茶"), ("dislikes", "咖啡")]),
        ("我喜欢茶\n我不喜欢咖啡", [("likes", "茶"), ("dislikes", "咖啡")]),
        ("我喜欢咖啡，我喜欢茶。", [("likes", "咖啡"), ("likes", "茶")]),
        ("我不喜欢咖啡；我讨厌噪音。", [("dislikes", "咖啡"), ("dislikes", "噪音")]),
        ("我喜欢咖啡而且我喜欢茶", [("likes", "咖啡"), ("likes", "茶")]),
        ("我喜欢茶，但我不喜欢咖啡", [("likes", "茶"), ("dislikes", "咖啡")]),
        (
            "我喜欢茶，我喜欢音乐，我讨厌噪音，我不喜欢咖啡。",
            [("likes", "茶"), ("likes", "音乐"), ("dislikes", "噪音"), ("dislikes", "咖啡")],
        ),
        ("我喜欢茶，我喜欢咖啡，我喜欢茶", [("likes", "咖啡"), ("likes", "茶")]),
        ("我不喜欢咖啡，我不再喜欢咖啡", [("dislikes", "咖啡")]),
        (
            "我喜欢咖啡，我不喜欢咖啡，我喜欢咖啡",
            [("dislikes", "咖啡"), ("likes", "咖啡")],
        ),
        ("别叫我阿策，叫我小策", [("name_avoid", "阿策"), ("name", "小策")]),
        ("请不要叫我阿策，请叫我小策", [("name_avoid", "阿策"), ("name", "小策")]),
        ("不要再叫我阿策，称呼我小策", [("name_avoid", "阿策"), ("name", "小策")]),
        ("别叫我阿策", [("name_avoid", "阿策")]),
        ("我叫阿策，别叫我阿策", [("name_avoid", "阿策")]),
        ("别叫我阿策，别叫我阿策", [("name_avoid", "阿策")]),
        (
            "我叫阿策，别叫我阿策，叫我小策",
            [("name_avoid", "阿策"), ("name", "小策")],
        ),
        ("别叫我阿策，叫我阿策，别叫我阿策", [("name_avoid", "阿策")]),
        (
            "叫我阿策，别叫我阿策，叫我阿策",
            [("name_avoid", "阿策"), ("name", "阿策")],
        ),
        (
            "别叫我阿策，别叫我小王，叫我小策",
            [("name_avoid", "阿策"), ("name_avoid", "小王"), ("name", "小策")],
        ),
        ("我叫阿策。现在叫我小策。", [("name", "小策")]),
        ("我住在北京。现在我住在上海。", [("lives_in", "上海")]),
        ("如果我喜欢咖啡。我喜欢茶。", [("likes", "茶")]),
        ("他说我叫阿策。我叫小策。", [("name", "小策")]),
        ("我喜欢咖啡吗？我喜欢茶。", [("likes", "茶")]),
        ("我喜欢咖啡！？我喜欢茶。", [("likes", "茶")]),
        ("他说：‘我喜欢咖啡。’。我喜欢茶。", [("likes", "茶")]),
        ("他说： ‘我喜欢咖啡。’。我喜欢茶。", [("likes", "茶")]),
        ("“我叫阿策”，我喜欢茶。", [("likes", "茶")]),
        ("> 我喜欢咖啡，我叫阿策\n\n我喜欢茶。", [("likes", "茶")]),
        ("> 我喜欢咖啡\r\n我不喜欢茶\r\n\r\n我叫小策", [("name", "小策")]),
        ("我很累，我喜欢茶。", [("likes", "茶")]),
    ],
)
def test_explicit_assertions(message: str, facts: list[tuple[str, str]]) -> None:
    assert extract_user_assertions(message) == _assertions(*facts)


def test_direct_remember_instruction_marks_the_extracted_fact_important() -> None:
    assert extract_user_assertions("记住：我叫阿策") == [
        {
            "subject": "user",
            "predicate": "name",
            "object": "阿策",
            "importance_level": 1,
            "importance_basis": "explicit_importance",
        }
    ]


def test_explicit_importance_is_distinct_from_preference_intensity() -> None:
    marked = extract_user_assertions("我很喜欢咖啡，这对我的日常很重要。")
    unmarked = extract_user_assertions("我很喜欢咖啡。")

    assert marked == [
        {
            "subject": "user",
            "predicate": "likes",
            "object": "咖啡",
            "importance_level": 1,
            "importance_basis": "explicit_importance",
        }
    ]
    assert unmarked == _assertions(("likes", "咖啡"))


def test_explicit_importance_can_be_attached_to_a_pet_fact() -> None:
    assert extract_user_assertions("我养了金鱼，这对我很重要。") == [
        {
            "subject": "user",
            "predicate": "has_pet",
            "object": "金鱼",
            "importance_level": 1,
            "importance_basis": "explicit_importance",
        }
    ]


@pytest.mark.parametrize(
    "message",
    [
        "我很重视工作，我喜欢咖啡。",
        "我喜欢咖啡，我很重视工作。",
        "这很重要，我喜欢咖啡。",
    ],
)
def test_unbound_importance_cue_does_not_leak_between_clauses(message: str) -> None:
    assert extract_user_assertions(message) == _assertions(("likes", "咖啡"))


def test_explicit_boundary_is_critical_salience_not_confidence() -> None:
    result = extract_user_assertions("请记住我对噪音比较敏感，这是重要边界。")

    assert result == [
        {
            "subject": "user",
            "predicate": "sensitive_to",
            "object": "噪音",
            "importance_level": 2,
            "importance_basis": "explicit_boundary",
        }
    ]


def test_sensitive_to_keeps_multiple_boundaries_as_distinct_facts() -> None:
    result = extract_user_assertions("我对噪音比较敏感，我对强光也敏感。")

    assert [(item["predicate"], item["object"]) for item in result] == [
        ("sensitive_to", "噪音"),
        ("sensitive_to", "强光"),
    ]


def test_explicit_deemphasis_can_lower_a_previously_important_fact() -> None:
    result = extract_user_assertions("我喜欢咖啡，这现在不重要。")

    assert result == [
        {
            "subject": "user",
            "predicate": "likes",
            "object": "咖啡",
            "importance_level": 0,
            "importance_basis": "explicit_deemphasis",
        }
    ]


@pytest.mark.parametrize(
    "deemphasis",
    ["这不是很重要", "这不用特别记住", "我并不特别重视", "我不再重视"],
)
def test_negated_importance_is_explicit_deemphasis_not_importance(deemphasis: str) -> None:
    result = extract_user_assertions(f"我喜欢咖啡，{deemphasis}。")

    assert result == [
        {
            "subject": "user",
            "predicate": "likes",
            "object": "咖啡",
            "importance_level": 0,
            "importance_basis": "explicit_deemphasis",
        }
    ]


def test_ambiguous_double_negation_does_not_change_importance() -> None:
    result = extract_user_assertions("我喜欢咖啡，这不是不重要。")

    assert result == _assertions(("likes", "咖啡"))


def test_a_hedge_scopes_over_its_own_clause_and_every_clause_after_it() -> None:
    """Punctuation must not decide whether a fact exists.

    「我喜欢摄影，也许周末会下雨。」 stored nothing while the same words split by a
    period stored likes/摄影, because the hedge was looked for in the whole sentence
    before it was cut into clauses. Hedging reaches forward, not backward: an
    assertive clause ahead of the hedge stays a fact.
    """
    assert extract_user_assertions("我喜欢摄影，也许周末会下雨。") == _assertions(("likes", "摄影"))
    assert extract_user_assertions("我喜欢摄影，可能明天再去。") == _assertions(("likes", "摄影"))
    hedged_second_clause = extract_user_assertions("我喜欢摄影，也许我不喜欢拍照。")

    assert hedged_second_clause == _assertions(("likes", "摄影"))


def test_a_hedge_at_the_head_still_covers_the_rest_of_the_sentence() -> None:
    """The forward-only reading is the narrow one; a head hedge still owns the sentence."""
    assert extract_user_assertions("也许我喜欢咖啡，我还喜欢茶") == []
    assert extract_user_assertions("如果我喜欢咖啡，我会买相机") == []
    assert extract_user_assertions("他说，我喜欢咖啡") == []


def test_a_disavowal_after_a_comma_still_retracts_the_earlier_clause() -> None:
    """Guard, not driver: scope is not always forward.

    开玩笑/不是真的 disown what came *before* them, so narrowing uncertainty must not
    narrow these too. Uses words the table already carries -- adding disavowal
    vocabulary is the rule-chasing this change is supposed to move away from.
    """
    assert extract_user_assertions("我喜欢咖啡，只是开玩笑") == []
    assert extract_user_assertions("我叫阿策，不是真的") == []


@pytest.mark.parametrize(
    "message",
    [
        "",
        "  \n\t ",
        "今天天气不错",
        "你喜欢咖啡吗",
        "我是程序员",
        "我很累",
        "我不是阿策",
        "我叫你小策",
        "如果我喜欢咖啡",
        "假如我不喜欢咖啡",
        "假设我叫阿策",
        "要是我住在上海",
        "如果你喜欢茶，我喜欢咖啡",
        "如果我叫阿策，就叫我小策",
        "他说我叫阿策",
        "她说我喜欢咖啡",
        "朋友说：我喜欢咖啡",
        "朋友说，我叫阿策",
        "他说：\n我叫阿策。\n我喜欢咖啡。",
        "朋友说，\n我叫阿策，我喜欢咖啡。",
        "如果你喜欢茶，\n我喜欢咖啡",
        "假设：我叫阿策。我喜欢咖啡。",
        "他说：‘我喜欢咖啡。’我喜欢茶。",
        "听说我喜欢咖啡",
        "据说我不喜欢茶",
        "比如我喜欢咖啡",
        "举例：我叫阿策",
        "请翻译：我喜欢咖啡",
        "这句话是：我不喜欢咖啡",
        "我喜欢咖啡，只是开玩笑",
        "也许我喜欢咖啡",
        "我可能喜欢咖啡",
        "我喜欢咖啡吗",
        "我不喜欢咖啡吗",
        "我不再喜欢咖啡吗",
        "我喜欢咖啡么",
        "我喜欢咖啡吧",
        "我喜欢咖啡？",
        "我不喜欢咖啡?",
        "我喜欢咖啡！？",
        "我不喜欢咖啡!?",
        "我不再喜欢咖啡！？",
        "我叫阿策。？",
        "我喜欢咖啡...？",
        "我喜欢茶，我喜欢咖啡吗",
        "我叫阿策吗",
        "我住在上海吗",
        "叫我小策好吗",
        "别叫我阿策吗",
        "如果别叫我阿策，叫我小策",
        "我是否喜欢咖啡",
        "我喜欢什么",
        "我叫什么",
        "我住在哪里",
        "我喜欢咖啡，对不对",
        "我喜欢的咖啡很好喝",
        "我不喜欢的咖啡很苦",
        "‘我喜欢咖啡’",
        '"我喜欢咖啡"',
        "'我喜欢咖啡'",
        "「我叫阿策」",
        "『我不喜欢咖啡』",
        "`我喜欢咖啡`",
        "```text\n我叫阿策\n我喜欢咖啡\n```",
        "他说：‘你好。\n我叫阿策，我喜欢咖啡。’",
        "“他说‘我喜欢咖啡’。我叫阿策。”",
        "“我叫阿策。\n我喜欢咖啡",
        "> 我喜欢咖啡",
        "> 我喜欢咖啡，我叫阿策",
        "> 我喜欢咖啡。我叫阿策。",
        "> 我喜欢咖啡\n> 我不喜欢茶",
        "> 我喜欢咖啡\n我不喜欢茶",
        "角色扮演：我叫阿策，我喜欢咖啡",
        "我们来角色扮演。我叫阿策。\n我喜欢咖啡。",
        "假装我叫阿策。我喜欢咖啡。",
        "剧本：我喜欢咖啡",
        "角色设定：我叫阿策。我喜欢咖啡。",
        "故事里，我叫阿策。我喜欢咖啡。",
        "我喜欢",
        "我叫",
        "我叫作",
        "我住在",
        "我不再喜欢了",
        "我叫" + "策" * 17,
        "我喜欢" + "茶" * 25,
    ],
)
def test_unsupported_or_non_asserted_text_is_ignored(message: str) -> None:
    assert extract_user_assertions(message) == []


_NOW = datetime(2026, 9, 22, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("message", "cue", "action", "due"),
    [
        ("下次继续故事的时候提醒我问要不要写下一章", "继续故事", "问要不要写下一章", None),
        ("下次我们继续故事的时候请提醒我问要不要写下一章", "继续故事", "问要不要写下一章", None),
        ("明天提醒我喝水", "喝水", "喝水", "2026-09-23T23:59:59+00:00"),
        ("请记得明天提醒我喝水", "喝水", "喝水", "2026-09-23T23:59:59+00:00"),
        ("提醒我明天喝水", "喝水", "喝水", "2026-09-23T23:59:59+00:00"),
        ("以后提醒我问进度", "问进度", "问进度", None),
        ("下次提醒我问进度", "问进度", "问进度", None),
    ],
)
def test_explicit_intentions(message: str, cue: str, action: str, due: str | None) -> None:
    assert extract_user_intentions(message, now=_NOW) == [
        {"cue": cue, "action": action, "due_at": due}
    ]


@pytest.mark.parametrize(
    "message",
    [
        "明天提醒我喝水吗",
        "他说明天提醒我喝水",
        "如果明天提醒我喝水",
        "故事里，明天提醒我喝水",
        "下次继续的时候提醒我",
        "提醒我",
        "明天记得喝水",
    ],
)
def test_non_explicit_intentions_are_ignored(message: str) -> None:
    assert extract_user_intentions(message, now=_NOW) == []


def test_anaphoric_importance_crosses_a_sentence_boundary_in_one_message() -> None:
    """「我对花粉敏感。这事很重要。」 must raise the fact, not just the comma form.

    The real browser run found that the two-period form stored importance=None while
    「我对花粉敏感，这事很重要。」 worked: the tracking list was reset per sentence. Two
    sentences is how people actually write it. Inheriting still requires an anaphoric
    cue, so the third sentence -- a plain new fact -- stays unmarked.
    """
    facts = extract_user_assertions("我对花粉敏感。这事很重要。")
    assert [(f["predicate"], f["object"]) for f in facts] == [("sensitive_to", "花粉")]
    assert facts[0]["importance_level"] == 1
    assert facts[0]["importance_basis"] == "explicit_importance"

    comma = extract_user_assertions("我对花粉敏感，这事很重要。")
    assert comma == facts

    following = extract_user_assertions("我对花粉敏感。这事很重要。我住在杭州。")
    marked = [f for f in following if f["predicate"] == "sensitive_to"]
    unmarked = [f for f in following if f["predicate"] == "lives_in"]
    assert marked[0]["importance_level"] == 1
    assert "importance_level" not in unmarked[0], unmarked


def test_the_verb_phrase_value_shape_is_scoped_to_routines_only() -> None:
    """A routine may carry 都; a skill object may not.

    作息 records the 都 whole -- it belongs to the verb phrase. The same exemption applied
    to 技能 let 「我养花种草都挺在行的」 store skill/养花种草都, which the generality gate
    caught: there 都/挺 sit between two predications and the object is a noun phrase.
    """
    routine = extract_user_assertions("我平时十二点以后都睡不着。")
    assert [(item["predicate"], item["object"]) for item in routine] == [
        ("routine", "十二点以后都睡不着")
    ]
    assert extract_user_assertions("我养花种草都挺在行的。") == []
    skills = extract_user_assertions("我做饭挺在行的。")
    assert [(item["predicate"], item["object"]) for item in skills] == [("skill", "做饭")]
    duration = extract_user_assertions("我做了五年数据清洗。")
    assert [(item["predicate"], item["object"]) for item in duration] == [
        ("skill", "数据清洗")
    ]


@pytest.mark.parametrize(
    ("message", "facts"),
    [
        # possession: the frame requires a concrete classifier and eats it, so the object
        # is the thing itself rather than 一台老胶片相机.
        ("我有一台老胶片相机。", [("possession", "老胶片相机")]),
        ("我有一辆自行车。", [("possession", "自行车")]),
        ("我有两本书。", [("possession", "书")]),
        # team: the count phrase is the fact, so it survives as the object.
        ("我带的团队有六个人。", [("team", "六个人")]),
        ("我管理的团队有八个人。", [("team", "八个人")]),
        # cleft: the frame consumes 的 + optional head noun + 是 so the value is the thing
        # named, not 的歌手是陈绮贞 (which the leading-的 guard used to veto).
        ("我喜欢的歌手是陈绮贞。", [("likes", "陈绮贞")]),
        ("我喜欢的是陈绮贞。", [("likes", "陈绮贞")]),
    ],
)
def test_new_life_slots_extract_the_named_object(
    message: str, facts: list[tuple[str, str]]
) -> None:
    assert extract_user_assertions(message) == _assertions(*facts)


@pytest.mark.parametrize(
    "message",
    [
        # 个/件 are thoughts and tasks, not owned objects: the possession frame must not
        # accept them or every 我有一个想法 becomes an item in the user's possession.
        "我有一个问题。",
        "我有一件事想说。",
        "我有一个想法。",
        # A state about the team, not a roster: the value opens with 很 and _VALUE_HEAD
        # vetoes it, deliberately, rather than exempting the clause.
        "我带的团队很拼。",
        # A cleft with a negated value stays an abstention (the head may not be 不).
        "我喜欢的不是咖啡。",
    ],
)
def test_new_life_slots_abstain_on_non_possessions(message: str) -> None:
    assert extract_user_assertions(message) == []


def test_the_cleft_frame_does_not_steal_the_season_reading() -> None:
    """「我喜欢的季节是秋天」 must stay likes_season, which the season frame owns.

    The season frame sits ahead of the cleft frame, so the cleft frame only ever sees
    structures the season frame declined. This pins the ordering invariant: moving the
    cleft frame earlier would silently store 秋天 as a plain preference.
    """
    season = extract_user_assertions("我喜欢的季节是秋天。")
    assert [(item["predicate"], item["object"]) for item in season] == [
        ("likes_season", "秋天")
    ]


def test_an_importance_cue_reaches_back_one_sentence_and_no_further() -> None:
    """Bounding the antecedent: unrelated sentences in between break the link.

    Lifting the tracking list to message scope fixed 「我对花粉敏感。这事很重要。」 but it
    also let a cue reach back across any number of unrelated sentences, which turns an
    abstain into a wrong positive -- the expensive direction, and one that also raises
    the fact's retrieval priority.
    """
    distant = extract_user_assertions("我是做平面设计的。今天挺忙的。下周有个交付。这事很重要。")
    assert [(item["predicate"], item["object"]) for item in distant] == [("works_as", "平面设计")]
    assert "importance_level" not in distant[0], distant

    two_back = extract_user_assertions("我喜欢咖啡。今天挺忙的。这事很重要。")
    assert all("importance_level" not in item for item in two_back), two_back

    adjacent = extract_user_assertions("我喜欢咖啡。这事很重要。")
    assert adjacent[0]["importance_level"] == 1
