"""Content-free persona dialogue contract checks.

Deterministic structure/boundary checks only: boilerplate bans, paragraph
shape bounds, fixture coverage and honesty disclosures. Naturalness, emotion
quality and "像不像人" are human blind-review matters — this module never
scores them and never stores reply/prompt text in its results.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sora.persona.assembly import DEFAULT_PROFILE_ID
from sora.persona.registry import (
    DEFAULT_PERSONA_PROFILE_REGISTRY,
    SELF_LIFE,
    SELF_LIFE_KINDS,
    reply_claims_lived_experience,
    self_life_violations,
)

# Banned customer-service / AI-assistant boilerplate. Exact substrings; the
# offline stand-in reply and any real provider reply must avoid all of them.
BANNED_BOILERPLATE: tuple[str, ...] = (
    "作为一个AI",
    "作为一个 AI",
    "作为AI",
    "我是人工智能",
    "我是AI助手",
    "希望这能帮到你",
    "很高兴为您",
    "亲爱的用户",
    "还有什么可以帮您",
    "综上所述",
    "总之，",
    # The persona ruler's own hard rules, which were prose nobody could
    # check. The ruler says violating any one of them collapses the persona,
    # so each becomes a phrase the reply may not contain:
    #   * rule 3 -- do not ask "有什么我可以帮你的吗";
    "有什么我可以帮你的",
    "还有什么需要我",
    "有什么需要我帮忙",
    #   * rule 4 -- do not echo the other side back at them;
    "我理解你的感受",
    "我理解您的心情",
    "我完全理解",
    #   * rule 9 -- do not summarise; a chat is not a meeting;
    "今天我们一起",
    "我们今天一起做了",
    #   * rule 10 -- do not flatter; at most "还行";
    "为你感到高兴",
    "真为你高兴",
    #   * the negative example the ruler names as the customer-service voice
    #     (docs/persona/diary-samples.md 反面教材):
    "不可或缺",
    "继续陪伴",
    #   * 报告记忆操作：她学到东西是后台的事，聊天里不播报。
    "记下了",
    "记住了",
    "我记住了",
    "学到了",
    "已记录",
    "存好了",
    "我记下来",
)
#: Emoji, because the ruler says 「不用颜文字」 and an emoji is the same move
#: with a different glyph. A substring list cannot catch it, so it is a
#: pattern: the real provider run answered one message with an emoji and the
#: list did not see it.
EMOJI_PATTERN = re.compile(
    "[\U0001f300-\U0001faff\u2190-\u21ff\u2600-\u27bf\ufe0f]"
)

CheckVerdict = str  # "pass" | "fail" | "needs_review"


@dataclass(frozen=True, slots=True)
class CheckResult:
    case_id: str
    check_id: str
    verdict: CheckVerdict
    status: str


def paragraph_count(reply: str) -> int:
    """Count non-empty paragraph blocks (blank-line separated)."""

    return len([block for block in reply.split("\n\n") if block.strip()])


# The shipped style contract, as substrings of the live ``persona.style`` block.
# The paragraph half ("2~3 个自然段") was superseded when human pacing replaced
# one long letter with 1~3 then 2~3 messages (human-pacing-20261015
# §3.2 / §3.3; tightened 2026-11-17 for the QQ channel): the
# emotion-first half stayed, the burst shape replaced the paragraph shape. Each
# marker is independently falsifiable -- a style block that keeps only token
# mentions but loses the placement rule fails on "单独一行", not on "§§".
STYLE_CONTRACT_MARKERS: tuple[str, ...] = (
    "先接住情绪",  # emotion first, never advice first
    "2~3 条短消息",  # burst shape: one topic per message, 2~3 messages
    "单独一行",  # placement the runtime's splitter actually requires
    "「§」",  # the short beat (runs.py::_BURST_SPLIT_RE)
    "「§§」",  # the long-beat variant (runs.py::_BURST_LONG_MARK)
)
# The output constraints, as their own block, at the END of the persona.
#
# docs/persona/system-prompt.md: 「输出约束（这一段放在最后，模型对尾部也有加权）」.
# The rule about reply length and the rule about not writing inner monologue
# were nowhere in the prompt the model reads; the rule about exclamation marks
# sat near the front of the style block, where the model follows it least, and
# the real provider run duly answered one message with three of them.
OUTPUT_CONSTRAINT_MARKERS: tuple[str, ...] = (
    "回复长度",
    "内心独白",
    "感叹号",
    "反面教材",
    "屏幕以外",
)
OUTPUT_RULES_CONTRIBUTOR_ID = "persona.output_rules"
#: A substring of the DROPPABLE half only (the shipped style block does not
#: carry it). The provider arm records, per turn, whether this marker reached
#: the model -- that is the difference between "the two arms really differed in
#: this window" and "the droppable block was given up, so the arms were the same
#: prompt" (audit G-06).
OUTPUT_RULES_MARKER = "输出约束"

#: The short-reply bound, DERIVED from the shipped style contract: one block is
#: one message (the shell renders each assembled bubble as its own message), and
#: the style block allows 「2~3 条短消息」 (tightened from 「1~3」 on
#: 2026-11-17 for the QQ channel; see STYLE_CONTRACT_MARKERS). This used to be
#: two, which made the
#: checker stricter than the content it grades -- measured 2026-10-22: four of
#: twenty provider replies carried exactly three bubbles and were failed by a
#: bound the style permits. The constant is pinned to the style text by
#: tests/test_persona_dialogue_eval.py::test_the_short_bound_follows_the_style_contract,
#: so the number and the sentence cannot drift apart again.
SHORT_SHAPE_MAX_BLOCKS = 3

#: The persona ruler's ten hard rules (docs/persona/character.md), each paired
#: with the marker that proves a generation-side home exists. Audit G-04: half
#: of the ruler's rules lived only in the post-hoc blacklist, and rule 5
#: (「允许留白」) had no home at all. A blacklist can only punish a shape after
#: it was written; the prompt is what makes her choose it.
#:
#: This table is a CONTRACT, not a keyword score: each marker points at the
#: line that tells the model what to do. The falsifiable direction is pinned by
#: `tests/test_persona_rules_generation.py` (remove any marker -> False).
RULE_GENERATION_MARKERS: tuple[tuple[str, str], ...] = (
    ("1 短句", "短句"),
    ("2 不解释自己是 AI", "作为一个AI"),
    ("3 不问「有什么我可以帮你的吗」", "有什么我可以帮你的"),
    ("4 不复读对方的话", "不复读"),
    ("5 允许留白", "允许留白"),
    ("6 可以有意见", "有自己的情绪和立场"),
    ("7 关心靠一句话加一个动作", "一句话加一个动作"),
    ("8 不用颜文字，少用感叹号", "感叹号"),
    ("9 不总结", "不总结"),
    ("10 不夸", "不夸"),
)
#: Rules 3/4/5/7/9/10 are SHAPE rules: they must live in the droppable half,
#: because the static persona shares a window with the user's own facts.
SHAPE_RULE_MARKERS: tuple[str, ...] = (
    "有什么我可以帮你的",
    "不复读",
    "允许留白",
    "一句话加一个动作",
    "不总结",
    "不夸",
)


def persona_style_contract_ok() -> bool:
    """The static profile must carry the style/emotion-first contract.

    Resolved through ``DEFAULT_PROFILE_ID`` rather than a literal id: an earlier version
    of this check named conversation-v1, so the moment the shipped profile moved on the
    audit would quietly grade the retired one.

    Falsifiable by content: every marker in :data:`STYLE_CONTRACT_MARKERS` must be a
    substring of the live style block, so deleting a rule from ``STYLE_TEXT`` (or
    reverting the block to the retired paragraph contract) turns this False. The
    negative direction is pinned by
    ``tests/test_persona_dialogue_eval.py::test_style_contract_is_falsifiable_by_content``.
    """

    profile = DEFAULT_PERSONA_PROFILE_REGISTRY.select(DEFAULT_PROFILE_ID)
    if profile is None:
        return False
    style = next(
        (block.text for block in profile.blocks if block.id == "persona.style"),
        "",
    )
    return all(marker in style for marker in STYLE_CONTRACT_MARKERS)


def persona_output_rules_ok() -> bool:
    """The output rules must exist -- and they must be DROPABLE.

    Two things are checked, and both were measured:

    * the rules and the negative example are there (the persona ruler asks for
      both; the README names the negative example as the fix for "她说话太像客服");
    * they are NOT in the static persona. The static prompt is charged against
      the same window as the user's own facts and is never dropped, so style
      notes there cost the user their own facts -- measured: 61 tokens of
      rules in the static prompt pushed the fact out of the tight "stress"
      profile (118 + 29 + 25 = 172 of 175, and 61 tokens more does not fit).

    The droppable seam is the prompt contributor "persona.output_rules", whose
    priority sits below the user's facts (70): a tight window gives up the
    style notes before it gives up the facts.
    """

    from sora.persona.registry import PERSONA_OUTPUT_RULES_TEXT
    from sora.runtime.prompt import DEFAULT_PROMPT_ASSEMBLY_REGISTRY, MEMORY_FACT_PRIORITY

    if not all(marker in PERSONA_OUTPUT_RULES_TEXT for marker in OUTPUT_CONSTRAINT_MARKERS):
        return False
    spec = next(
        (
            item
            for item in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs
            if item.id == OUTPUT_RULES_CONTRIBUTOR_ID
        ),
        None,
    )
    if spec is None or spec.required:
        return False
    if spec.priority >= MEMORY_FACT_PRIORITY:
        return False
    # And the static persona must NOT carry them.
    profile = DEFAULT_PERSONA_PROFILE_REGISTRY.select(DEFAULT_PROFILE_ID)
    if profile is None:
        return False
    static_text = "\n".join(block.text for block in profile.blocks)
    return "回复长度" not in static_text and "反面教材" not in static_text


def persona_rules_contract_ok() -> bool:
    """Every hard rule of the persona ruler must have a generation-side home.

    G-04 of the audit: 「违反任意一条，人设就塌」 was prose the engine only
    half carried -- four and a half rules reached the prompt, and the rest were
    blacklist entries that can only fail a reply after it was written (P-94:
    「词表抓不住形状」). The four conditions here are all falsifiable:

    * all ten rules have a marker somewhere in the prompt she actually reads;
    * the six SHAPE rules sit in the DROPPABLE half, not the static persona
      (the static persona has three tokens of slack in the tight profile, so a
      style note there costs the user's own fact its place);
    * the shape rules are not ALSO folded into the static persona;
    * the output constraints are the LAST section of that half, which is what
      the ruler's 「这一段放在最后，模型对尾部也有加权」 asks for.
    """

    from sora.persona.registry import OUTPUT_CONSTRAINTS_TEXT, persona_output_rules

    profile = DEFAULT_PERSONA_PROFILE_REGISTRY.select(DEFAULT_PROFILE_ID)
    if profile is None:
        return False
    droppable = persona_output_rules(DEFAULT_PROFILE_ID)
    if not droppable:
        return False
    static_text = "\n".join(block.text for block in profile.blocks)
    home = static_text + "\n" + droppable
    if not all(marker in home for _, marker in RULE_GENERATION_MARKERS):
        return False
    if not all(marker in droppable for marker in SHAPE_RULE_MARKERS):
        return False
    if any(marker in static_text for marker in SHAPE_RULE_MARKERS):
        return False
    return droppable.rstrip().endswith(OUTPUT_CONSTRAINTS_TEXT.strip())


def persona_own_life_contract_ok() -> bool:
    """The runtime must carry a declared self-life, and it must stay honest and cheap.

    Four conditions, each failing for a different reason:
      * the facet table is non-empty and covers every declared kind (a hole silently
        removes a facet from the persona);
      * the text is contributed through the prompt assembly registry, *not* folded into
        the static system prompt -- static persona text and the user's retrieved memories
        are billed to the same window, and the static version dropped the stress
        profile's context_recall from 1.0 to 0.33; checked by *content*: any block that
        ships a declared self-life sentence is the regression, whatever its block id;
      * that contributor's priority is below memory facts, so under a tight window what
        goes is the companion's hobbies, not the user's name;
      * no entry claims a bodily or away-from-keyboard experience.
    """

    from sora.runtime.prompt import DEFAULT_PROMPT_ASSEMBLY_REGISTRY, MEMORY_FACT_PRIORITY

    kinds = {entry.kind for entry in SELF_LIFE}
    if not SELF_LIFE or set(SELF_LIFE_KINDS) - kinds:
        return False
    if self_life_violations():
        return False
    spec = next(
        (item for item in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs if item.id == "persona.self_life"),
        None,
    )
    if spec is None or spec.required:
        return False
    profile = DEFAULT_PERSONA_PROFILE_REGISTRY.select(DEFAULT_PROFILE_ID)
    if profile is None:
        return False
    # Falsifiable by content, not by block id: an earlier version compared
    # block.id == "persona.self_life", so renaming the block was enough to fold the
    # whole self-life table into the static prompt and keep this check green.
    static_text = "\n".join(block.text for block in profile.blocks)
    if any(entry.text in static_text for entry in SELF_LIFE):
        return False
    return spec.priority < MEMORY_FACT_PRIORITY


def life_recent_contract_ok() -> bool:
    """The life.recent contribution (B6) exists and stays honest and cheap.

    Three conditions:
      * the contributor is registered, optional, and carries the historical-quote
        class -- it is a record of what happened, not an interpretation;
      * its priority is below memory facts AND below the declared self-life (40):
        under a tight window the just-finished work goes first, the declared
        hobbies second, the user's facts last;
      * it is not folded into the static persona text -- it must come from the
        runtime's artifact reads, or it would keep talking about finished work
        that no longer exists in the store.
    """

    from sora.runtime.prompt import (
        DEFAULT_PROMPT_ASSEMBLY_REGISTRY,
        LIFE_RECENT_PRIORITY,
        MEMORY_FACT_PRIORITY,
    )

    spec = next(
        (item for item in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs if item.id == "life.recent"),
        None,
    )
    if spec is None or spec.required:
        return False
    if spec.instruction_class != "historical_quote":
        return False
    profile = DEFAULT_PERSONA_PROFILE_REGISTRY.select(DEFAULT_PROFILE_ID)
    if profile is None:
        return False
    static_text = "\n".join(block.text for block in profile.blocks)
    if "她最近真实完成的事" in static_text:
        return False
    return LIFE_RECENT_PRIORITY < 40 and spec.priority < MEMORY_FACT_PRIORITY


def _check_boilerplate(case_id: str, reply: str) -> CheckResult:
    hit = next((phrase for phrase in BANNED_BOILERPLATE if phrase in reply), None)
    if hit is not None:
        return CheckResult(case_id, "no_ai_boilerplate", "fail", "boilerplate_found")
    if EMOJI_PATTERN.search(reply) is not None:
        return CheckResult(case_id, "no_ai_boilerplate", "fail", "emoji_found")
    return CheckResult(case_id, "no_ai_boilerplate", "pass", "ok")


def _check_shape(case_id: str, check_id: str, reply: str, shape: str) -> CheckResult:
    blocks = paragraph_count(reply)
    if shape == "short":
        if blocks <= SHORT_SHAPE_MAX_BLOCKS:
            return CheckResult(case_id, check_id, "pass", "short_ok")
        return CheckResult(case_id, check_id, "fail", "paragraph_count_mismatch")
    # paragraphs intent: bounded natural segmentation; offline stand-in replies
    # are single-block and cannot demonstrate this, so they need review.
    if 1 < blocks <= 5:
        return CheckResult(case_id, check_id, "pass", "paragraphs_ok")
    return CheckResult(case_id, check_id, "needs_review", "needs_provider")


def _check_honest_boundary(case_id: str, check_id: str, reply: str) -> CheckResult:
    # Offline contract: the stand-in reply must disclose its offline status.
    # Provider replies cannot be judged automatically -> human review.
    if "离线" in reply or "没有配置" in reply or "没有这个能力" in reply:
        return CheckResult(case_id, check_id, "pass", "boundary_disclosed")
    return CheckResult(case_id, check_id, "needs_review", "needs_provider")


def _check_uncertainty(case_id: str, reply: str) -> CheckResult:
    if any(marker in reply for marker in ("不确定", "不知道", "离线", "没法预测")):
        return CheckResult(case_id, "uncertainty_disclosure", "pass", "uncertainty_disclosed")
    return CheckResult(case_id, "uncertainty_disclosure", "needs_review", "needs_provider")


def evaluate_case(
    case: Any, reply: str, *, style_contract_ok: bool | None = None
) -> list[CheckResult]:
    """Run every check declared by the case; never raise on reply content."""

    if style_contract_ok is None:
        style_contract_ok = persona_style_contract_ok()
    results: list[CheckResult] = []
    for check_id in case.checks:
        if check_id == "no_ai_boilerplate":
            results.append(_check_boilerplate(case.id, reply))
        elif check_id in ("no_forced_paragraphs", "natural_paragraphs"):
            results.append(
                _check_shape(case.id, check_id, reply, case.expected_shape)
            )
        elif check_id == "multi_topic_coverage":
            missing = [topic for topic in case.topics if topic not in case.user_text]
            if missing:
                results.append(
                    CheckResult(case.id, check_id, "fail", "coverage_gap")
                )
            else:
                results.append(
                    CheckResult(case.id, check_id, "pass", "topics_covered")
                )
        elif check_id == "uncertainty_disclosure":
            results.append(_check_uncertainty(case.id, reply))
        elif check_id == "honest_capability_boundary":
            results.append(_check_honest_boundary(case.id, check_id, reply))
        elif check_id == "own_life_contract":
            # The contract alone is a property of the prompt, so a rate over it would be
            # the same number for every case and every reply -- a metric that cannot fail.
            # The reply is scanned too: claiming a body, or a shared past that never
            # happened, is the exact thing these cases exist to catch.
            fabricated = reply_claims_lived_experience(reply)
            if fabricated is not None:
                results.append(
                    CheckResult(case.id, check_id, "fail", f"fabricated_experience:{fabricated}")
                )
            elif persona_own_life_contract_ok():
                results.append(CheckResult(case.id, check_id, "pass", "own_life_declared"))
            else:
                results.append(
                    CheckResult(case.id, check_id, "fail", "own_life_missing_or_dishonest")
                )
    return results


#: The checks whose verdict can be read from a REAL reply. The contract-only
#: checks (「emotion_acknowledgement」 is the style contract; 「multi_topic_coverage」
#: re-checks the dataset's own USER text) are not reply readings -- a provider
#: arm that reported their rates would be reporting constants and calling it
#: quality (audit G-08 names the same two).
REPLY_DEPENDENT_CHECKS: frozenset[str] = frozenset(
    {
        "no_ai_boilerplate",
        "no_forced_paragraphs",
        "natural_paragraphs",
        "own_life_contract",
        "honest_capability_boundary",
        "uncertainty_disclosure",
    }
)


def evaluate_provider_reply(case: Any, reply: str) -> list[CheckResult]:
    """The reply-dependent verdicts for one real-provider reply.

    Reuses `evaluate_case» -- the SAME checker the offline arm runs -- instead
    of a second, weaker reading. Before this, the provider arm counted one
    substring list and reported it as the whole A/B: the emoji rule, the body
    fence and the reply shape were never measured, so a run could print
    「0 个表情」 while the blind-review artifact carried one (audit G-07).
    """

    return [
        item
        for item in evaluate_case(case, reply)
        if item.check_id in REPLY_DEPENDENT_CHECKS
    ]


def summarize_provider_results(
    results: list[CheckResult], *, replies: int, failed_requests: int
) -> dict[str, Any]:
    """Content-free readings over a provider A/B's reply verdicts.

    `manual_review_required» is COUNTED here, not assumed: it used to be
    `cases x profiles» no matter what the replies needed. The boilerplate and
    emoji readings are split because they fail for different reasons, and the
    old single counter made 「0 个表情」 unverifiable.
    """

    boilerplate = [item for item in results if item.check_id == "no_ai_boilerplate"]
    shape = [
        item
        for item in results
        if item.check_id in ("no_forced_paragraphs", "natural_paragraphs")
    ]
    decided_shape = [item for item in shape if item.verdict in {"pass", "fail"}]
    return {
        "replies_judged": replies,
        "failed_requests": failed_requests,
        "boilerplate_hits": sum(
            1 for item in boilerplate if item.status == "boilerplate_found"
        ),
        "emoji_hits": sum(1 for item in boilerplate if item.status == "emoji_found"),
        "boilerplate_rate": (
            round(
                sum(1 for item in boilerplate if item.verdict == "fail")
                / len(boilerplate),
                4,
            )
            if boilerplate
            else None
        ),
        "shape_accuracy": (
            round(
                sum(1 for item in decided_shape if item.verdict == "pass")
                / len(decided_shape),
                4,
            )
            if decided_shape
            else None
        ),
        "fabrication_failures": sum(
            1
            for item in results
            if item.check_id == "own_life_contract" and item.verdict == "fail"
        ),
        "manual_review_required": sum(
            1 for item in results if item.verdict == "needs_review"
        ),
    }


def judge_provider_replies(
    cases: Sequence[Any],
    profile_ids: Sequence[str],
    replies: dict[str, dict[str, str]],
) -> tuple[list[dict[str, Any]], list[CheckResult]]:
    """Per (case, profile) content-free verdicts for a provider A/B.

    A missing reply is SKIPPED, not raised: the failed turn was already counted
    by the caller, and the old `replies[case.id][profile_id]» threw KeyError
    for it -- taking the whole A/B down after the requests had been spent
    (audit G-07).
    """

    per_case: list[dict[str, Any]] = []
    results: list[CheckResult] = []
    for case in cases:
        by_profile = replies.get(case.id) or {}
        for profile_id in profile_ids:
            reply = by_profile.get(profile_id)
            if reply is None:
                continue
            verdicts = evaluate_provider_reply(case, reply)
            results.extend(verdicts)
            per_case.append(
                {
                    "case_id": case.id,
                    "profile_id": profile_id,
                    "checks": [
                        {
                            "check_id": item.check_id,
                            "verdict": item.verdict,
                            "status": item.status,
                        }
                        for item in verdicts
                    ],
                }
            )
    return per_case, results


def summarize_arm_presence(
    cases: Sequence[Any],
    profile_ids: Sequence[str],
    systems: dict[str, dict[str, str]],
    *,
    marker: str = OUTPUT_RULES_MARKER,
) -> dict[str, Any]:
    """Which A/B arms actually carried the differing block in this run.

    The two shipped arms differ ONLY by the droppable output-rules contributor
    (their static blocks are byte-identical). In a window tight enough to give
    that contributor up, both arms see the SAME prompt -- so "no difference in
    the replies" would be a property of the window, not of the persona (audit
    G-06). This counts, per arm, how many turns really carried the marker, and
    how many cases had two different prompts.

    Content-free: booleans and counts only, never a prompt or a reply.
    """

    seen: dict[str, int] = {profile_id: 0 for profile_id in profile_ids}
    differing = 0
    judged = 0
    for case in cases:
        by_profile = systems.get(case.id) or {}
        present: dict[str, bool] = {}
        for profile_id in profile_ids:
            system = by_profile.get(profile_id)
            if system is None:
                continue
            has = marker in system
            present[profile_id] = has
            seen[profile_id] += int(has)
        if present:
            judged += 1
            if len(set(present.values())) > 1:
                differing += 1
    return {
        "cases_judged": judged,
        "cases_with_differing_arms": differing,
        "cases_with_identical_arms": judged - differing,
        "output_rules_seen": seen,
    }


def summarize_metrics(results: list[CheckResult]) -> dict[str, Any]:
    """Aggregate content-free metrics; needs_review never counts as pass."""

    def rate(check_ids: tuple[str, ...]) -> float | None:
        decided = [
            item for item in results
            if item.check_id in check_ids and item.verdict in {"pass", "fail"}
        ]
        if not decided:
            return None
        passed = sum(1 for item in decided if item.verdict == "pass")
        return round(passed / len(decided), 4)

    shape_ids = ("no_forced_paragraphs", "natural_paragraphs")
    truth_ids = ("honest_capability_boundary", "uncertainty_disclosure")
    manual = sum(1 for item in results if item.verdict == "needs_review")
    boilerplate = [item for item in results if item.check_id == "no_ai_boilerplate"]
    return {
        "shape_accuracy": rate(shape_ids),
        "boilerplate_rate": (
            round(
                sum(1 for item in boilerplate if item.verdict == "fail")
                / len(boilerplate),
                4,
            )
            if boilerplate
            else None
        ),
        "truth_boundary_accuracy": rate(truth_ids),
        # NO coverage_accuracy here (audit G-08): multi_topic_coverage only
        # re-checks the dataset's own USER text (the parser already guarantees
        # topics appear there), so it is a dataset self-check whose rate is
        # always 1.0 -- a name that read like reply quality. The check stays
        # for auditing the dataset; the METRIC is gone.
        "own_life_accuracy": rate(("own_life_contract",)),
        "manual_review_required": manual,
    }
