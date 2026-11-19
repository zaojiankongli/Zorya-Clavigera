"""人格标尺的十条硬规矩，每一条都要有生成侧的落点（审计 G-04）。

Design source: docs/persona/character.md 说「这些是约束，不是风格建议。
违反任意一条，人设就塌」，然后列了十条。审计量到引擎只覆盖了四条半：
规矩 3/4/9/10 只存在于事后黑名单，规矩 5（「允许留白」）连黑名单都没有——
而 P-94 自己写着「词表抓不住形状」。

本文件钉住：

- **十条规矩一条不缺**：表驱动，每条对得上一个生成侧 marker；
- **形状规矩在可丢的那一半**：不在静态人格里（静态人格与用户事实共用窗口）；
- **拆掉任意一条 marker → 契约变红**：能变红才算契约；
- **输出约束是那一半的最后一段**：标尺写着「这一段放在最后」；
- **留白是完整回复**：「嗯。」「……」不判不完整；
- **那块文本有预算上界**：不许悄悄长成一篇作文。

Nothing here runs a Provider.
"""

from __future__ import annotations

import pytest

from sora.evaluation_data import PersonaDialogueCase
from sora.persona import dialogue_eval
from sora.persona import registry as persona_registry
from sora.persona.assembly import DEFAULT_PROFILE_ID
from sora.persona.dialogue_eval import (
    RULE_GENERATION_MARKERS,
    SHAPE_RULE_MARKERS,
    evaluate_case,
    persona_rules_contract_ok,
)
from sora.persona.registry import (
    DEFAULT_PERSONA_PROFILE_REGISTRY,
    NEGATIVE_EXAMPLE_TEXT,
    OUTPUT_CONSTRAINTS_TEXT,
    PERSONA_OUTPUT_RULES_TEXT,
    SHAPE_RULES_TEXT,
)
from sora.runtime.context import estimate_token_cost
from sora.runtime.prompt import (
    DEFAULT_PROMPT_ASSEMBLY_REGISTRY,
    MEMORY_FACT_PRIORITY,
)

#: The whole droppable half must stay small: it competes with her own life (40)
#: and the output rules are dropped before the user's facts (70), but a block
#: that quietly grows into an essay still costs every normal turn. Measured
#: 2026-10-22: 109 tokens after the shape rules landed (48 more than the 61
#: P-99 shipped); the budget leaves room for a few more rules, not for an essay.
RULES_TOKEN_BUDGET = 200


def _short_case() -> PersonaDialogueCase:
    return PersonaDialogueCase(
        id="PERS-05",
        intent="short_greeting",
        user_text="嗯",
        expected_shape="short",
        checks=("no_ai_boilerplate", "no_forced_paragraphs"),
        topics=(),
    )


def _static_text() -> str:
    profile = DEFAULT_PERSONA_PROFILE_REGISTRY.select(DEFAULT_PROFILE_ID)
    assert profile is not None
    return "\n".join(block.text for block in profile.blocks)


def test_every_hard_rule_has_a_generation_side_home() -> None:
    """**十条规矩，一条不缺**：每条都要指得到一个进提示词的句子。"""

    droppable = persona_registry.persona_output_rules(DEFAULT_PROFILE_ID)
    assert droppable, "the shipped profile lost its droppable rules half"
    home = _static_text() + "\n" + droppable
    # The table itself must cover all ten; a silently shortened table would make
    # the contract easier to pass.
    assert len(RULE_GENERATION_MARKERS) == 10
    for rule, marker in RULE_GENERATION_MARKERS:
        assert marker in home, f"{rule}: no generation-side home for {marker!r}"
    assert persona_rules_contract_ok() is True


def test_the_shape_rules_are_droppable_and_not_static() -> None:
    """**形状规矩在可丢的那一半**：静态人格与用户事实共用窗口。"""

    static = _static_text()
    for marker in SHAPE_RULE_MARKERS:
        assert marker in PERSONA_OUTPUT_RULES_TEXT, f"{marker} is not in the rules half"
        assert marker not in static, f"{marker} was folded into the static persona"
    spec = next(
        (
            item
            for item in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs
            if item.id == "persona.output_rules"
        ),
        None,
    )
    assert spec is not None, "the droppable contributor is gone"
    assert spec.required is False
    assert spec.priority < MEMORY_FACT_PRIORITY, (
        "a style note must never outrank the user's own facts"
    )


def _registry_without(marker: str):
    """The shipped profile with one marker stripped from every block.

    Rule 1's home is the STATIC style block while rules 3/4/5/7/9/10 live in
    the droppable half, so a falsifiability check that only rewrites one half
    would pass for the wrong reason on the other. Each marker is removed from
    the whole prompt (both halves), which is exactly the regression the
    contract exists to catch.
    """

    from sora.persona.registry import (
        PersonaBlockSpec,
        PersonaProfile,
        PersonaProfileRegistry,
    )

    profile = DEFAULT_PERSONA_PROFILE_REGISTRY.select(DEFAULT_PROFILE_ID)
    assert profile is not None
    blocks = tuple(
        PersonaBlockSpec(
            id=block.id,
            version=block.version,
            order=block.order,
            section=block.section,
            text=block.text.replace(marker, ""),
        )
        for block in profile.blocks
    )
    return PersonaProfileRegistry().register(
        PersonaProfile(
            id=profile.id,
            version=profile.version,
            blocks=blocks,
        )
    )


def test_the_rules_contract_is_falsifiable_by_removal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """**拆掉任意一条 marker → 契约必须变红**（只能为真的检查等于没有）。"""

    assert persona_rules_contract_ok() is True
    for rule, marker in RULE_GENERATION_MARKERS:
        mutated = PERSONA_OUTPUT_RULES_TEXT.replace(marker, "")
        monkeypatch.setattr(
            persona_registry,
            "persona_output_rules",
            lambda _profile_id, text=mutated: text,
        )
        monkeypatch.setattr(
            dialogue_eval,
            "DEFAULT_PERSONA_PROFILE_REGISTRY",
            _registry_without(marker),
        )
        assert persona_rules_contract_ok() is False, (
            f"removing {marker!r} ({rule}) must break the contract"
        )


def test_the_output_constraints_are_the_last_section() -> None:
    """**输出约束是最后一段**（标尺：「这一段放在最后，模型对尾部也有加权」）。"""

    assert PERSONA_OUTPUT_RULES_TEXT.rstrip().endswith(OUTPUT_CONSTRAINTS_TEXT.strip())
    assert PERSONA_OUTPUT_RULES_TEXT.index(SHAPE_RULES_TEXT) < (
        PERSONA_OUTPUT_RULES_TEXT.index(OUTPUT_CONSTRAINTS_TEXT)
    )


def test_blank_replies_count_as_complete() -> None:
    """**「嗯。」「……」是完整回复**：短回复不许被判成不完整。"""

    case = _short_case()
    for reply in ("嗯。", "……", "行。", "不知道。"):
        results = evaluate_case(case, reply)
        assert all(item.verdict == "pass" for item in results), (reply, results)
    # Negative control: the check can still fail, so the pass above means
    # something. Four blocks is past the style's 2~3 messages; three is still
    # short, which is why the bound follows the style contract.
    three = evaluate_case(case, "一\n\n二\n\n三")
    assert next(i for i in three if i.check_id == "no_forced_paragraphs").verdict == "pass"
    rambling = evaluate_case(case, "一\n\n二\n\n三\n\n四")
    shape = next(item for item in rambling if item.check_id == "no_forced_paragraphs")
    assert shape.verdict == "fail"


def test_the_real_run_failures_are_named_as_negatives() -> None:
    """**真跑出来的失败形状进入反面教材**（P-122）。

    An 8-turn real run produced three shapes the positive rules already forbid:
    报时（「现在是六点五十九」）、解释机制（「我又不是摄像头」）、
    编造看见/身体（「你顶着黑眼圈」「我刚睡醒」）。 Naming the SHAPE as a
    negative is the lever that remains when a small model ignores the rule.
    """

    # "洗把脸/在床上" is NOT in this list: the timer line itself now forbids
    # inferring where he is (P-123), and 24 more tokens in this droppable block
    # evicted the user's own quote under the 210-token stress profile
    # (measured by test_cognitive_commit.py). A negative example is not free.
    for shape in ("六点五十九", "摄像头", "刚睡醒", "黑眼圈"):
        assert shape in NEGATIVE_EXAMPLE_TEXT, shape
    assert persona_rules_contract_ok() is True
    # The block still fits its budget after growing.
    assert estimate_token_cost(PERSONA_OUTPUT_RULES_TEXT) <= RULES_TOKEN_BUDGET


def test_the_rules_half_stays_within_its_token_budget() -> None:
    """**预算上界**：那一半文本要小到能待在正常回合里。"""

    tokens = estimate_token_cost(PERSONA_OUTPUT_RULES_TEXT)
    assert tokens <= RULES_TOKEN_BUDGET, (
        f"the droppable rules half grew to {tokens} tokens (budget {RULES_TOKEN_BUDGET})"
    )


def test_output_rules_forbid_reporting_memory_actions() -> None:
    assert "不报告记忆操作" in OUTPUT_CONSTRAINTS_TEXT
    assert "记下了" in OUTPUT_CONSTRAINTS_TEXT
