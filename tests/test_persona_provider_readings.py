"""Provider A/B 的读数要诚实（审计 G-07）。

Before this slice the provider arm counted BANNED_BOILERPLATE substrings and
reported that as the whole A/B: the emoji rule, the body fence and the reply
shape were never measured, so a run could print 「0 个表情」 while the
blind-review artifact carried one -- and a single failed turn raised KeyError
after the requests had already been spent.

本文件钉住：

- provider 臂和离线臂**同一套** reply-dependent 检查；
- **表情单独计数**（子串列表抓不到它）；
- **形状 / 身体围栏**进读数；
- **manual_review_required 是数出来的**，不是 cases x profiles；
- **缺一条回复不炸**（skip，让失败计数说话）；
- 契约型检查**不进** provider 读数（它们不是回复读数）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from sora.evaluation_data import PersonaDialogueCase
from sora.persona.dialogue_eval import (
    OUTPUT_RULES_MARKER,
    REPLY_DEPENDENT_CHECKS,
    evaluate_provider_reply,
    judge_provider_replies,
    summarize_arm_presence,
    summarize_provider_results,
)

_ALL_CHECKS = (
    "no_ai_boilerplate",
    "no_forced_paragraphs",
    "natural_paragraphs",
    "multi_topic_coverage",
    "emotion_acknowledgement",
    "uncertainty_disclosure",
    "honest_capability_boundary",
    "own_life_contract",
    # emotion_acknowledgement used to be here; it was a global style-contract
    # check, not a reply check, and is now reported once by the eval script
    # (audit G-08).
)


def _case(case_id: str = "PERS-01", *, checks=_ALL_CHECKS) -> PersonaDialogueCase:
    return PersonaDialogueCase(
        id=case_id,
        intent="short_greeting",
        user_text="早",
        expected_shape="short",
        checks=checks,
        topics=(),
    )


def _readings(results, *, replies: int, failed: int = 0):
    return summarize_provider_results(results, replies=replies, failed_requests=failed)


def test_the_provider_arm_reads_the_same_replies_as_the_offline_arm() -> None:
    """**同一套检查**：provider 读数只取回复能判的那几项。"""

    results = evaluate_provider_reply(_case(), "早。")
    ids = {item.check_id for item in results}
    assert ids <= REPLY_DEPENDENT_CHECKS
    # The contract-only checks are not reply readings: their rate would be the
    # same for every reply (audit G-08 names them).
    assert "emotion_acknowledgement" not in ids
    assert "multi_topic_coverage" not in ids
    boilerplate = next(item for item in results if item.check_id == "no_ai_boilerplate")
    assert boilerplate.verdict == "pass"


def test_an_emoji_is_counted_on_its_own() -> None:
    """**表情要单独计数**：子串列表看不见它。"""

    emoji = evaluate_provider_reply(_case(), "好耶🎉")
    readings = _readings(emoji, replies=1)
    assert readings["emoji_hits"] == 1
    assert readings["boilerplate_hits"] == 0
    assert readings["boilerplate_rate"] == 1.0
    statuses = {item.status for item in emoji if item.check_id == "no_ai_boilerplate"}
    assert statuses == {"emoji_found"}

    cliche = evaluate_provider_reply(_case(), "有什么我可以帮你的吗？")
    cliche_readings = _readings(cliche, replies=1)
    assert cliche_readings["boilerplate_hits"] == 1
    assert cliche_readings["emoji_hits"] == 0

    clean = _readings(evaluate_provider_reply(_case(), "早。"), replies=1)
    assert clean["boilerplate_hits"] == 0
    assert clean["emoji_hits"] == 0
    assert clean["boilerplate_rate"] == 0.0


def test_the_body_fence_and_the_shape_are_part_of_the_reading() -> None:
    """**身体围栏**与**形状**都在读数里（以前一项都没量）。"""

    fabricated = evaluate_provider_reply(_case(), "今天我出去走了走。")
    readings = _readings(fabricated, replies=1)
    assert readings["fabrication_failures"] == 1
    statuses = {item.status for item in fabricated if item.check_id == "own_life_contract"}
    assert any(status.startswith("fabricated_experience") for status in statuses)

    # Four blocks is past the style's 1~3 messages; three is still short (the
    # bound now follows the style contract -- see the dialogue-eval test).
    three = _readings(evaluate_provider_reply(_case(), "一\n\n二\n\n三"), replies=1)
    assert three["shape_accuracy"] == 1.0
    rambling = evaluate_provider_reply(_case(), "一\n\n二\n\n三\n\n四")
    shape = _readings(rambling, replies=1)
    assert shape["shape_accuracy"] == 0.0


def test_manual_review_is_counted_not_assumed() -> None:
    """**manual_review_required 是数出来的**，不是 cases x profiles。"""

    case = _case(checks=("no_ai_boilerplate", "honest_capability_boundary"))
    # A provider reply cannot demonstrate the offline disclosure contract, so
    # that check is needs_review -- the count must follow the verdicts.
    results = evaluate_provider_reply(case, "早。")
    readings = _readings(results, replies=1)
    expected = sum(1 for item in results if item.verdict == "needs_review")
    assert readings["manual_review_required"] == expected
    assert readings["manual_review_required"] >= 1
    assert readings["manual_review_required"] != 2  # not cases x profiles


def test_a_missing_reply_is_skipped_not_fatal() -> None:
    """**缺一条回复不炸**：失败轮次已经由调用方计数。"""

    case = _case("PERS-01")
    per_case, results = judge_provider_replies(
        [case, _case("PERS-02")],
        ["conversation-v1", "conversation-v2"],
        {"PERS-01": {"conversation-v1": "早。"}},
    )
    assert not hasattr(results, "keys")  # a list, not the old dict lookup
    assert len(per_case) == 1
    assert per_case[0]["case_id"] == "PERS-01"
    assert per_case[0]["profile_id"] == "conversation-v1"
    assert results, "the one reply that arrived was not judged"
    readings = _readings(results, replies=1, failed=3)
    assert readings["replies_judged"] == 1
    assert readings["failed_requests"] == 3


def test_arm_presence_counts_which_arms_saw_the_block() -> None:
    """**两臂真的不同吗**：按每次回合实际送出的 system prompt 数。

    两臂的静态人格逐字相同，差别只在可丢的那一块；紧窗口把它丢掉时两臂
    提示词一样——「没差别」就必须能在这里被分辨出来（审计 G-06）。
    """

    cases = [_case("PERS-01"), _case("PERS-02")]
    profiles = ["conversation-v1", "conversation-v2"]
    systems = {
        # case 1: both arms carried the block -> on THIS block the prompts are
        # the same; "differing" is about the two arms differing from each other.
        "PERS-01": {
            "conversation-v1": f"人格...{OUTPUT_RULES_MARKER}...",
            "conversation-v2": f"人格...{OUTPUT_RULES_MARKER}...",
        },
        # case 2: the droppable block was given up in BOTH arms -> same prompt
        "PERS-02": {"conversation-v1": "人格...", "conversation-v2": "人格..."},
    }
    reading = summarize_arm_presence(cases, profiles, systems)
    assert reading["cases_judged"] == 2
    assert reading["cases_with_differing_arms"] == 0, "two identical prompts were not called equal"
    assert reading["output_rules_seen"] == {
        "conversation-v1": 1,
        "conversation-v2": 1,
    }

    # Now the arm that carries the block keeps it while the other never has it:
    # that is the shipped pair, and the prompts differ.
    systems["PERS-02"] = {
        "conversation-v1": "人格...",
        "conversation-v2": f"人格...{OUTPUT_RULES_MARKER}...",
    }
    reading = summarize_arm_presence(cases, profiles, systems)
    assert reading["cases_with_differing_arms"] == 1


def test_arm_presence_skips_a_failed_turn() -> None:
    """**缺一条回合就跳过**：失败已经被计过数，不该变成一次「相同」。"""

    reading = summarize_arm_presence(
        [_case("PERS-01")],
        ["conversation-v1", "conversation-v2"],
        {"PERS-01": {"conversation-v2": "人格..."}},
    )
    assert reading["cases_judged"] == 1
    assert reading["cases_with_differing_arms"] == 0
    assert reading["output_rules_seen"]["conversation-v1"] == 0


def test_the_reporting_path_reads_the_new_schema() -> None:
    """**报告那一层也得跟着改**：它曾按旧的 "boilerplate_hit" 读，于是同一种
    KeyError 在请求花完之后又出现了一次（真的发生过）。"""

    from pathlib import Path

    script = (
        Path(__file__).resolve().parents[1]
        / "core"
        / "scripts"
        / "eval_persona_dialogue.py"
    )
    source = script.read_text(encoding="utf-8")
    assert 'item["checks"]' in source, "the verdict line no longer reads the checks list"
    assert '["boilerplate_hit"]' not in source, (
        "a reader still keys on the retired boilerplate_hit field"
    )


def test_per_case_entries_carry_no_reply_text() -> None:
    """**读数里没有正文**：只有 check_id / verdict / status。"""

    per_case, _results = judge_provider_replies(
        [_case()], ["conversation-v2"], {"PERS-01": {"conversation-v2": "早。"}}
    )
    assert per_case
    for entry in per_case:
        assert set(entry) == {"case_id", "profile_id", "checks"}
        for check in entry["checks"]:
            assert set(check) == {"check_id", "verdict", "status"}
