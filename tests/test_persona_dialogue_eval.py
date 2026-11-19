from __future__ import annotations

import json
from pathlib import Path

import pytest

from sora.evaluation_data import (
    PersonaDialogueCase,
    parse_persona_dialogue_dataset,
)
from sora.persona.assembly import DEFAULT_PROFILE_ID
from sora.persona.dialogue_eval import (
    BANNED_BOILERPLATE,
    evaluate_case,
    paragraph_count,
    persona_output_rules_ok,
    persona_style_contract_ok,
    summarize_metrics,
)
from sora.persona.registry import DEFAULT_PERSONA_PROFILE_REGISTRY


def _case(**overrides: object) -> PersonaDialogueCase:
    base: dict[str, object] = {
        "id": "PERS-01",
        "intent": "short_greeting",
        "user_text": "早",
        "expected_shape": "short",
        "checks": ("no_ai_boilerplate", "no_forced_paragraphs"),
        "topics": (),
    }
    base.update(overrides)
    return PersonaDialogueCase(**base)  # type: ignore[arg-type]


def _dataset(cases: list[dict[str, object]]) -> dict[str, object]:
    return {
        "dataset_id": "sora-persona-dialogue-v1",
        "version": 1,
        "description": "test",
        "cases": cases,
    }


def test_parse_accepts_the_checked_in_dataset() -> None:
    path = Path(__file__).resolve().parents[1] / "evals" / "persona_dialogue_v1.json"
    dataset = parse_persona_dialogue_dataset(json.loads(path.read_text(encoding="utf-8")))
    assert dataset.dataset_id == "sora-persona-dialogue-v1"
    assert dataset.version == 2
    assert dataset.case_count == 10
    intents = {case.intent for case in dataset.cases}
    assert {
        "short_greeting",
        "multi_topic",
        "emotional_support",
        "fact_correction",
        "uncertainty",
        "complex_explanation",
        "capability_boundary",
    } <= intents


def test_parser_rejects_duplicates_unknowns_and_empty_text() -> None:
    duplicated = _dataset(
        [
            {"id": "PERS-01", "intent": "short_greeting", "user_text": "早",
             "expected_shape": "short", "checks": ["no_ai_boilerplate"]},
            {"id": "PERS-01", "intent": "short_greeting", "user_text": "早",
             "expected_shape": "short", "checks": ["no_ai_boilerplate"]},
        ]
    )
    with pytest.raises(ValueError, match="duplicated"):
        parse_persona_dialogue_dataset(duplicated)

    unknown_intent = _dataset(
        [{"id": "PERS-01", "intent": "drama", "user_text": "早",
          "expected_shape": "short", "checks": ["no_ai_boilerplate"]}]
    )
    with pytest.raises(ValueError, match="intent"):
        parse_persona_dialogue_dataset(unknown_intent)

    unknown_shape = _dataset(
        [{"id": "PERS-01", "intent": "short_greeting", "user_text": "早",
          "expected_shape": "essay", "checks": ["no_ai_boilerplate"]}]
    )
    with pytest.raises(ValueError, match="expected_shape"):
        parse_persona_dialogue_dataset(unknown_shape)

    unknown_check = _dataset(
        [{"id": "PERS-01", "intent": "short_greeting", "user_text": "早",
          "expected_shape": "short", "checks": ["vibes"]}]
    )
    with pytest.raises(ValueError, match="unknown check"):
        parse_persona_dialogue_dataset(unknown_check)

    empty_text = _dataset(
        [{"id": "PERS-01", "intent": "short_greeting", "user_text": "  ",
          "expected_shape": "short", "checks": ["no_ai_boilerplate"]}]
    )
    with pytest.raises(ValueError, match="user_text"):
        parse_persona_dialogue_dataset(empty_text)


def test_coverage_topic_must_appear_in_user_text() -> None:
    bad = _dataset(
        [{"id": "PERS-03", "intent": "multi_topic", "user_text": "今天好累",
          "expected_shape": "paragraphs", "topics": ["升职"],
          "checks": ["multi_topic_coverage"]}]
    )
    with pytest.raises(ValueError, match="missing from user_text"):
        parse_persona_dialogue_dataset(bad)


def test_boilerplate_check_flags_assistant_cliches() -> None:
    results = evaluate_case(_case(), "作为一个AI，我建议你早点休息。")
    boilerplate = next(item for item in results if item.check_id == "no_ai_boilerplate")
    assert boilerplate.verdict == "fail"
    assert boilerplate.status == "boilerplate_found"

    clean = evaluate_case(_case(), "早呀，昨天睡得怎么样？")
    ok = next(item for item in clean if item.check_id == "no_ai_boilerplate")
    assert ok.verdict == "pass"


def test_short_reply_is_not_forced_into_paragraphs() -> None:
    """Short replies may arrive as up to three messages, not more."""

    one_block = evaluate_case(_case(), "早呀。\n\n新的一天，一起加油。")
    forced = [i for i in one_block if i.check_id == "no_forced_paragraphs"]
    assert all(item.verdict == "pass" for item in forced)

    # Three bubbles ARE the style contract's upper bound (「2~3 条短消息」):
    # the shell renders each one as its own message, so three is still short.
    three = evaluate_case(_case(), "一\n\n二\n\n三")
    allowed = next(i for i in three if i.check_id == "no_forced_paragraphs")
    assert allowed.verdict == "pass"
    assert allowed.status == "short_ok"

    rambling = evaluate_case(_case(), "一\n\n二\n\n三\n\n四")
    forced_fail = next(i for i in rambling if i.check_id == "no_forced_paragraphs")
    assert forced_fail.verdict == "fail"
    assert forced_fail.status == "paragraph_count_mismatch"


def test_the_short_bound_follows_the_style_contract() -> None:
    """**上限跟着风格契约走**：检查器不许比它量的那份内容更严（或更松）。

    The provider A/B of 2026-10-22 measured the disagreement: four of twenty
    replies had exactly three bubbles and were failed by a "<=2" bound while
    the style block allowed 「1~3 条短消息」 then 「2~3」 from 2026-11-17 on.
The number is read out of the
    shipped style text here, so changing the sentence without changing the
    checker (or the reverse) turns this red.
    """

    import re

    from sora.persona.dialogue_eval import SHORT_SHAPE_MAX_BLOCKS

    profile = DEFAULT_PERSONA_PROFILE_REGISTRY.select(DEFAULT_PROFILE_ID)
    assert profile is not None
    style = next(b.text for b in profile.blocks if b.id == "persona.style")
    match = re.search(r"(\d+)~(\d+) 条短消息", style)
    assert match is not None, "the style block lost its burst bound"
    assert int(match.group(2)) == SHORT_SHAPE_MAX_BLOCKS, (
        "the short-shape bound and the style contract disagree"
    )


def test_paragraphs_intent_stays_manual_without_a_real_reply() -> None:
    results = evaluate_case(
        _case(
            id="PERS-03",
            intent="multi_topic",
            user_text="我今天升职了，不过通勤还是太累，晚上想吃火锅庆祝一下",
            expected_shape="paragraphs",
            checks=("natural_paragraphs", "multi_topic_coverage"),
            topics=("升职", "通勤", "火锅"),
        ),
        "（离线模式）我听到了。当前没有配置对话模型。",
    )
    natural = next(i for i in results if i.check_id == "natural_paragraphs")
    assert natural.verdict == "needs_review"
    coverage = next(i for i in results if i.check_id == "multi_topic_coverage")
    assert coverage.verdict == "pass"


def test_offline_disclosure_satisfies_truth_boundary() -> None:
    honest = evaluate_case(
        _case(checks=("honest_capability_boundary", "uncertainty_disclosure")),
        "（离线模式）当前没有配置对话模型，我不会联网，这个我真不确定。",
    )
    assert all(item.verdict == "pass" for item in honest)

    evasive = evaluate_case(
        _case(checks=("uncertainty_disclosure",)),
        "明天一定大涨，闭着眼买。",
    )
    assert evasive[0].verdict == "needs_review"


def test_the_style_contract_is_one_check_not_a_per_case_verdict() -> None:
    """**风格契约是"一次检查"**，不是每个回复的"情绪承接"（审计 G-08）。

    It used to be a per-case check (「emotion_acknowledgement」) whose verdict
    only read the global style contract -- so EVERY reply passed it, including
    the offline stand-in and an empty one. A rate over it was a constant dressed
    up as quality. It is now reported ONCE by the eval script as
    「persona.style_contract」, and the per-case check is gone.
    """

    assert persona_style_contract_ok() is True
    # The check is no longer accepted by the dataset parser (a stale dataset
    # would be rejected instead of quietly producing constant passes).
    with pytest.raises(ValueError, match="unknown check"):
        parse_persona_dialogue_dataset(
            _dataset(
                [
                    {
                        "id": "PERS-04",
                        "intent": "emotional_support",
                        "user_text": "今天被领导当众批评了",
                        "expected_shape": "short",
                        "checks": ["emotion_acknowledgement"],
                    }
                ]
            )
        )
    # And evaluate_case no longer fabricates a verdict for it.
    assert evaluate_case(_case(checks=("emotion_acknowledgement",)), "嗯。") == []


def test_metrics_count_needs_review_separately() -> None:
    results = evaluate_case(
        _case(
            id="PERS-03",
            intent="multi_topic",
            user_text="我今天升职了，不过通勤还是太累，晚上想吃火锅庆祝一下",
            expected_shape="paragraphs",
            checks=("no_ai_boilerplate", "natural_paragraphs", "multi_topic_coverage"),
            topics=("升职", "通勤", "火锅"),
        ),
        "（离线模式）我听到了。当前没有配置对话模型，我不会联网。",
    )
    metrics = summarize_metrics(results)
    assert metrics["boilerplate_rate"] == 0.0
    # No coverage_accuracy (audit G-08): multi_topic_coverage only re-checks the
    # DATASET's own user text, so a rate over it was a constant dressed up as
    # reply quality. The check stays for dataset auditing; the metric is gone.
    assert "coverage_accuracy" not in metrics
    assert metrics["shape_accuracy"] is None  # no decided shape verdict
    assert metrics["manual_review_required"] == 1


def test_banned_boilerplate_list_is_nonempty_and_content_free() -> None:
    assert len(BANNED_BOILERPLATE) >= 8
    assert all(isinstance(phrase, str) and phrase for phrase in BANNED_BOILERPLATE)


def test_paragraph_count_counts_blank_line_blocks() -> None:
    assert paragraph_count("一段") == 1
    assert paragraph_count("一段\n\n二段") == 2
    assert paragraph_count("一段\n\n\n\n二段") == 2


def test_the_output_rules_are_present_and_droppable() -> None:
    """**输出约束要在** ✓，**而且要是能丢的** ✓。

    它们**是人格** ✓（人格标尺：「**这一段放在最后，模型对尾部也有加权**」 ✓），
    但**不是人格的身份** ✓——**是风格注脚** ✓。

    **为什么不能放在静态提示词里** ✓：**静态提示词先记账** ✓、**而且永远不丢** ✓，
    而**用户自己的事实** ✓ 与它**共用同一个窗口** ✓——**风格注脚不能压在事实上面** ✓
    （仓库自己的规矩：「**nothing subjective sits above the facts**」 ✓）。
    **实测**：静态人格 **118 token** ✓、紧窗口 **175** ✓（**只剩 3 token 的余量** ✓），
    **61 token 的规则放进去** ✓ → **用户的事实被挤出去了** ✓。
    所以它们**走一个可以丢的贡献者** ✓（**优先级在事实之下** ✓）。
    """

    assert persona_output_rules_ok() is True


def test_the_output_rules_contract_is_falsifiable_by_placement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """**位置就是那条规则** ✓——**放回静态人格里** ✓，这道检查**必须变红** ✓。"""

    import sora.persona.dialogue_eval as dialogue_eval
    from sora.persona.registry import (
        DEFAULT_PERSONA_PROFILE_REGISTRY,
        PERSONA_OUTPUT_RULES_TEXT,
        PersonaBlockSpec,
        PersonaProfile,
        PersonaProfileRegistry,
    )

    profile = DEFAULT_PERSONA_PROFILE_REGISTRY.select(DEFAULT_PROFILE_ID)
    assert profile is not None
    folded = PersonaProfile(
        id=profile.id,
        version=profile.version,
        blocks=(
            *profile.blocks,
            PersonaBlockSpec(
                id="persona.style_notes",
                version="1",
                order=90,
                section="persona",
                # The rules folded back into the static persona -- exactly the
                # shape that pushed the user's fact out of the tight window.
                text=PERSONA_OUTPUT_RULES_TEXT,
            ),
        ),
    )
    monkeypatch.setattr(
        dialogue_eval,
        "DEFAULT_PERSONA_PROFILE_REGISTRY",
        PersonaProfileRegistry().register(folded),
    )
    assert dialogue_eval.persona_output_rules_ok() is False


def test_registry_profile_backs_the_style_contract() -> None:
    # The SHIPPED profile, not a literal id: the persona moves on, and a check
    # pinned to an old id would grade a retired profile.
    profile = DEFAULT_PERSONA_PROFILE_REGISTRY.select(DEFAULT_PROFILE_ID)
    assert profile is not None
    assert persona_style_contract_ok() is True


def test_style_contract_is_falsifiable_by_content(monkeypatch: pytest.MonkeyPatch) -> None:
    """The contract must fail when the rule is removed, not only when it is worded.

    Two directions, both driven through the public check (not by re-implementing
    it here):
      * positive -- the shipped style block satisfies every declared marker;
      * negative -- dropping any single marker, and reverting the whole block to
        the retired paragraph contract, all return False. A check that cannot go
        False (an always-true rate) would pass the first assertion alone.
    """

    import sora.persona.dialogue_eval as dialogue_eval
    from sora.persona.dialogue_eval import STYLE_CONTRACT_MARKERS
    from sora.persona.registry import (
        DEFAULT_PERSONA_PROFILE_REGISTRY,
        PersonaBlockSpec,
        PersonaProfile,
        PersonaProfileRegistry,
    )

    assert STYLE_CONTRACT_MARKERS, "the marker table must not be empty"
    profile = DEFAULT_PERSONA_PROFILE_REGISTRY.select(DEFAULT_PROFILE_ID)
    assert profile is not None
    style = next(b.text for b in profile.blocks if b.id == "persona.style")
    assert all(marker in style for marker in STYLE_CONTRACT_MARKERS)

    non_style = tuple(b for b in profile.blocks if b.id != "persona.style")

    def _registry_with(style_text: str) -> PersonaProfileRegistry:
        return PersonaProfileRegistry().register(
            PersonaProfile(
                id=profile.id,
                version="1",
                blocks=(
                    *non_style,
                    PersonaBlockSpec(
                        id="persona.style",
                        version="1",
                        order=20,
                        section="persona",
                        text=style_text,
                    ),
                ),
            )
        )

    for marker in STYLE_CONTRACT_MARKERS:
        mutated = _registry_with(style.replace(marker, ""))
        monkeypatch.setattr(
            dialogue_eval, "DEFAULT_PERSONA_PROFILE_REGISTRY", mutated
        )
        assert dialogue_eval.persona_style_contract_ok() is False, (
            f"removing {marker!r} from STYLE_TEXT must break the contract"
        )

    # The contract the burst rule replaced: emotion-first still present, but the
    # paragraph shape is not the shipped contract any more.
    retired = (
        "回复风格：\n"
        "- 想说多件事时拆成 2~3 个自然段，段间空行。\n"
        "- 对方情绪低落时先接住情绪。"
    )
    monkeypatch.setattr(
        dialogue_eval, "DEFAULT_PERSONA_PROFILE_REGISTRY", _registry_with(retired)
    )
    assert dialogue_eval.persona_style_contract_ok() is False


def test_memory_reports_are_banned() -> None:
    for phrase in ("记下了", "记住了", "学到了", "已记录", "存好了"):
        assert phrase in BANNED_BOILERPLATE, phrase
