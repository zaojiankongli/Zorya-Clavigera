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
    persona_output_constraints_ok,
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
    one_block = evaluate_case(_case(), "早呀。\n\n新的一天，一起加油。")
    forced = [i for i in one_block if i.check_id == "no_forced_paragraphs"]
    assert all(item.verdict == "pass" for item in forced)

    rambling = evaluate_case(_case(), "一\n\n二\n\n三\n\n四")
    forced_fail = next(i for i in rambling if i.check_id == "no_forced_paragraphs")
    assert forced_fail.verdict == "fail"
    assert forced_fail.status == "paragraph_count_mismatch"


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


def test_emotion_check_verifies_the_static_contract_not_keywords() -> None:
    assert persona_style_contract_ok() is True
    results = evaluate_case(
        _case(id="PERS-04", checks=("emotion_acknowledgement",)),
        "（离线模式）我听到了。",
    )
    emotion = next(i for i in results if i.check_id == "emotion_acknowledgement")
    assert emotion.verdict == "pass"
    assert emotion.status == "acknowledgement_contract_ok"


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
    assert metrics["coverage_accuracy"] == 1.0
    assert metrics["shape_accuracy"] is None  # no decided shape verdict
    assert metrics["manual_review_required"] == 1


def test_banned_boilerplate_list_is_nonempty_and_content_free() -> None:
    assert len(BANNED_BOILERPLATE) >= 8
    assert all(isinstance(phrase, str) and phrase for phrase in BANNED_BOILERPLATE)


def test_paragraph_count_counts_blank_line_blocks() -> None:
    assert paragraph_count("一段") == 1
    assert paragraph_count("一段\n\n二段") == 2
    assert paragraph_count("一段\n\n\n\n二段") == 2


def test_the_output_constraints_are_present_and_last() -> None:
    """**输出约束要在** ✓，**而且在最后** ✓。

    人格标尺：「这一段放在最后，模型对尾部也有加权」 ✓。
    """

    assert persona_output_constraints_ok() is True


def test_the_output_constraints_contract_is_falsifiable_by_position(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """**位置就是那条规则** ✓——挪回前面 ✓，这道检查**必须变红** ✓。"""

    import sora.persona.dialogue_eval as dialogue_eval
    from sora.persona.registry import (
        DEFAULT_PERSONA_PROFILE_REGISTRY,
        PersonaBlockSpec,
        PersonaProfile,
        PersonaProfileRegistry,
    )

    profile = DEFAULT_PERSONA_PROFILE_REGISTRY.select(DEFAULT_PROFILE_ID)
    assert profile is not None
    blocks = profile.sorted_blocks()
    moved = PersonaProfile(
        id=profile.id,
        version=profile.version,
        blocks=(
            *blocks[:-1],
            PersonaBlockSpec(
                id=blocks[-1].id,
                version="1",
                order=5,  # no longer last
                section="persona",
                text=blocks[-1].text,
            ),
        ),
    )
    monkeypatch.setattr(
        dialogue_eval,
        "DEFAULT_PERSONA_PROFILE_REGISTRY",
        PersonaProfileRegistry().register(moved),
    )
    assert dialogue_eval.persona_output_constraints_ok() is False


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
