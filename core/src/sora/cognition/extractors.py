"""Two extraction paths behind one seam: the rule table, then optional semantics.

Why a seam at all. ``extract_user_assertions`` was called directly from three places in
the runtime, so the only way to teach the companion more of a person's life was to add
another regex frame. Measured on ``evals/extractor_generality_cn_v1.json`` the frames
take recall from 29% to 96% of what the schema can hold, and the residue is not a
vocabulary problem: 我周末一般去跑步 has no preference verb, 我吃虾会起疹子 states a
cause and a symptom rather than a sensitivity, 我家有只狗叫豆豆 puts the animal's name
in a second clause. Those need similarity, not a sixth frame.

What keeps the second path safe:

* it sees only clauses the rule table abstained on, and those clauses come from the
  same guard pass (fictional framing, reported speech, hypothesis, questions are
  already dropped), so semantics cannot re-open a suppression;
* it may only name a predicate the product already declares;
* its output is a proposal with confidence below the rule table's, and it can never
  replace or contradict a rule hit on the same clause;
* it degrades to nothing at all when no embedding client is configured. 零 Provider is
  a hard constraint, so "unconfigured" means no call and no candidate, not a guess.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from sora.cognition.encoding import (
    extract_user_assertions,
    residual_span,
    unclaimed_clauses,
)
from sora.cognition.predicates import MULTI_VALUED_PREDICATES, VERB_PHRASE_PREDICATES
from sora.cognition.retrieval import _PREDICATE_EMBED  # noqa: SLF001 - the declared inventory
from sora.cognition.salience import extract_importance_signal
from sora.ports.embedding import EmbeddingClient
from sora.vector_math import cosine_similarity

# The rule table's own confidence. Later strategies must sit below it -- the semantic
# path sees only what the table abstained on, and it is fuzzier by construction.
RULE_CONFIDENCE = 1.0
# RULE_CONFIDENCE, so a semantic guess never outranks something the rule table read.
SEMANTIC_CONFIDENCE_CEILING = 0.7

# These two are NOT set here. A sweep over evals/extractor_generality_cn_v1.json with a
# local hashed character-ngram embedder (recorded in
# docs/compose/spec/extractor-generality-20260928.md) showed no threshold separates the
# good from the bad: 我平时喝美式 scored 0.577 against has_pet with a 0.577 margin, and
# 我女儿喜欢跳舞 scored 0.192 -- a third-party statement that would have become a user
# fact. Margin gating cannot help when the wrong predicate wins with a high score, so a
# real BERT-class embedding model has to be measured before any number goes here.
# None means uncalibrated, and the strategy will not build. Fill both numbers from a
# measured sweep and nothing else changes; that is the whole activation path.
SEMANTIC_MIN_COSINE: float | None = None
SEMANTIC_MIN_MARGIN: float | None = None

# Where the semantic path looks. Seeds are written in RESIDUAL form -- what
# encoding.residual_span() hands back after the subject and framing are stripped --
# because comparing a stripped clause against a full sentence would measure the
# scaffolding rather than the content.
#
# They must not be copied out of the evaluation sentences: a seed equal to the span the
# eval feeds it scores cosine 1.0 by construction, which is a measurement of the seed
# list, not of the model. tests/test_extraction_seam.py fences that exactly.
_SEMANTIC_SEEDS: dict[str, tuple[str, ...]] = {
    "likes": (
        "夜跑", "打游戏", "看老电影", "爬山", "露营", "摄影", "手冲咖啡",
        "弹吉他", "做饭", "逛博物馆", "骑行", "游泳", "看小说", "听音乐",
    ),
    "dislikes": ("加班", "挤地铁", "排队", "香菜", "太吵", "开长会", "熬夜", "二手烟"),
    # works_as and likes_season are deliberately absent: they are single-valued slots,
    # and the pipeline refuses to fill a single-valued slot from a fuzzy span. Seeding
    # them would be decoration -- the group can never produce anything.
    # test_every_seeded_predicate_can_actually_be_stored_by_the_pipeline keeps the seed
    # table and the cardinality table from drifting apart again.
    "sensitive_to": ("花粉", "猫毛", "尘螨", "海鲜", "酒精", "乳糖", "紫外线", "青霉素"),
    "has_pet": ("养猫", "养狗", "一只三花", "仓鼠", "兔子", "鹦鹉", "乌龟"),
}


@dataclass(frozen=True, slots=True)
class ExtractionProposal:
    """One candidate fact, with the strategy that produced it and its own confidence."""

    predicate: str
    object: str
    strategy: str
    confidence: float
    clause: str


class ClauseStrategy(Protocol):
    """A strategy that proposes facts from clauses somebody else already vetted."""

    name: str
    requires_provider: bool

    async def propose(self, clauses: Sequence[str]) -> list[ExtractionProposal]: ...


class SemanticClauseStrategy:
    """Cosine against declared per-predicate seeds, for clauses the rules abstained on."""

    name = "semantic"
    requires_provider = True

    def __init__(
        self,
        embedding: EmbeddingClient,
        *,
        seeds: dict[str, tuple[str, ...]],
        min_cosine: float,
        min_margin: float,
        confidence_ceiling: float = SEMANTIC_CONFIDENCE_CEILING,
    ) -> None:
        if not seeds:
            raise ValueError("a semantic strategy needs at least one seeded predicate")
        unknown = sorted(set(seeds) - set(_PREDICATE_EMBED))
        if unknown:
            raise ValueError(f"seeded predicates are not declared by the product: {unknown}")
        self._embedding = embedding
        self._seeds = dict(seeds)
        self._min_cosine = min_cosine
        self._min_margin = min_margin
        self._ceiling = confidence_ceiling
        self._seed_vectors: dict[str, list[list[float]]] | None = None

    async def _vectors(self) -> dict[str, list[list[float]]]:
        if self._seed_vectors is not None:
            return self._seed_vectors
        names = [name for name, words in self._seeds.items() if words]
        flat = [word for name in names for word in self._seeds[name]]
        raw = await self._embedding.embed_many(flat)
        vectors: dict[str, list[list[float]]] = {}
        index = 0
        for name in names:
            block = raw[index : index + len(self._seeds[name])]
            index += len(self._seeds[name])
            group = [vector for vector in block if vector]
            if group:
                # Only predicates with at least one usable seed are kept. Keeping an
                # empty group would leave this dict truthy and let clauses be embedded
                # against nothing to compare them to.
                vectors[name] = group
        self._seed_vectors = vectors
        return vectors

    async def propose(self, clauses: Sequence[str]) -> list[ExtractionProposal]:
        residuals = [(clause, residual_span(clause)) for clause in clauses]
        usable = [(clause, text) for clause, text in residuals if text]
        if not usable:
            return []
        vectors = await self._vectors()
        if not vectors:
            return []
        encoded = await self._embedding.embed_many([text for _clause, text in usable])
        proposals: list[ExtractionProposal] = []
        for (clause, text), vector in zip(usable, encoded, strict=True):
            if not vector:
                continue
            scored = sorted(
                (
                    (max(cosine_similarity(vector, seed) for seed in group), name)
                    for name, group in vectors.items()
                    if group
                ),
                reverse=True,
            )
            if not scored:
                continue
            best, predicate = scored[0]
            tied = [name for score, name in scored if score == best]
            if len(tied) > 1:
                # Exactly equally plausible: which one wins would be the sort order's
                # choice, not the text's. The margin gate catches near-ties, but a
                # tie it cannot see would silently pick a predicate by name.
                continue
            runner_up = scored[1][0] if len(scored) > 1 else float("-inf")
            if best < self._min_cosine or best - runner_up < self._min_margin:
                # Either nothing is close enough to call, or two predicates are
                # distinguishable only by a hair. Guessing between them is the expensive
                # direction: a wrong predicate attributes a life fact the user never
                # framed that way.
                continue
            proposals.append(
                ExtractionProposal(
                    predicate=predicate,
                    object=text,
                    strategy=self.name,
                    confidence=min(self._ceiling, best),
                    clause=clause,
                )
            )
        return proposals

#: 决策模型给出谓语概率的下限。与查询改写的门槛同值：低于它说明模型自己在几个
#: 谓语之间犹豫，而记错一条事实比少记一条贵。
STRUCTURED_MIN_PROBABILITY = 0.6
#: 结构化抽取的置信度上限。低于规则表的 1.0，所以规则事实永远排在它前面。
STRUCTURED_CONFIDENCE_CEILING = 0.85


class StructuredModelClauseStrategy:
    """Ask the configured decision model which declared predicate a clause states.

    Same seam and same guards as the semantic strategy: it only sees clauses the
    rule table abstained on (already screened for reports, questions, hypotheses and
    fiction), it may only name a declared multi-valued predicate, and its proposal
    sits below the rule table's confidence. A single-valued slot is never filled from
    here -- name and lives_in are claims only the user's own words may set.

    Zero Provider is structural: no decision model means the factory returns None and
    this class is never constructed, so an unconfigured install cannot call anything.
    """

    name = "structured_model"
    requires_provider = True

    def __init__(
        self,
        decision: Any,
        *,
        min_probability: float = STRUCTURED_MIN_PROBABILITY,
        confidence_ceiling: float = STRUCTURED_CONFIDENCE_CEILING,
    ) -> None:
        if not 0 < min_probability <= 1:
            raise ValueError("min_probability must be in (0, 1]")
        self._decision = decision
        self._min_probability = min_probability
        self._ceiling = confidence_ceiling

    async def propose(self, clauses: Sequence[str]) -> list[ExtractionProposal]:
        residuals = [(clause, residual_span(clause)) for clause in clauses]
        usable = [(clause, text) for clause, text in residuals if text]
        if not usable:
            return []
        predicates = sorted(MULTI_VALUED_PREDICATES)
        options = [*predicates, "none"]
        description = predicate_description(predicates)
        questions = [
            {
                "kind": "choice",
                "question": f"这句话陈述了用户的哪一类事实？不是一条事实就选 none：{text}",
                "options": options,
                "description": description,
            }
            for _clause, text in usable
        ]
        answers = await self._decision.decide("记忆抽取：只判断类别，不补充内容", questions)
        if not answers or len(answers) != len(usable):
            return []
        proposals: list[ExtractionProposal] = []
        for (clause, text), probabilities in zip(usable, answers, strict=True):
            if len(probabilities) != len(options):
                continue
            best = max(range(len(probabilities)), key=probabilities.__getitem__)
            if probabilities[best] < self._min_probability:
                continue
            predicate = options[best]
            if predicate == "none":
                continue
            proposals.append(
                ExtractionProposal(
                    predicate=predicate,
                    # 频度副词不是事实内容，是事实发生的频率：名词型槽位要与规则表
                    # 对同一句话产出的对象同形（都是 喝咖啡），否则
                    # 「我不喜欢咖啡了」按对象相等找不到它。动词短语型槽位反过来，
                    # 「每天跑步」里的 每天 就是那条作息本身，必须留着。
                    object=(
                        text
                        if predicate in VERB_PHRASE_PREDICATES
                        else _without_leading_frequency(text)
                    ),
                    strategy=self.name,
                    confidence=min(self._ceiling, float(probabilities[best])),
                    clause=clause,
                )
            )
        return proposals


#: 结构化通道再剥一层的频度副词。residual_span 已经剥掉主语、习惯副词与程度副词，
#: 但「偶尔」「经常」不在那张表里，于是「我偶尔喝咖啡」会变成 object=偶尔喝咖啡。
#: 最长优先：偶尔会 必须排在 偶尔 之前被读到。
_LEADING_FREQUENCY = (
    "偶尔会", "时不时", "有时候", "经常", "常常", "总是", "一直",
    "每天", "每周", "每月", "每年", "偶尔", "有时",
)


def _without_leading_frequency(text: str) -> str:
    """Drop leading frequency adverbs; keep the text when nothing else is left."""

    trimmed = text
    changed = True
    while changed and trimmed:
        changed = False
        for word in _LEADING_FREQUENCY:
            if trimmed.startswith(word):
                trimmed = trimmed[len(word) :].lstrip("，,、的 ")
                changed = True
                break
    return trimmed if len(trimmed) >= 2 else text


def predicate_description(predicates: Sequence[str]) -> str:
    """One closed-option menu: declared predicate id plus its Chinese meaning.

    Read from the retrieval inventory instead of a second hand-written list. The
    query rewrite asks the same decider the same kind of question, and a menu that
    was copy-edited there once already dropped six predicates the model could have
    chosen.
    """

    parts = [f"{name}={_PREDICATE_EMBED[name]}" for name in predicates]
    parts.append("none=不是一条事实")
    return "；".join(parts)


def structured_strategy_from_env(decision: Any | None) -> ClauseStrategy | None:
    """Build the structured strategy only when a decision model is configured.

    The rule table stays first: this strategy is handed only the clauses the table
    abstained on, and it can never replace or contradict a rule hit.
    """

    if decision is None:
        return None
    if getattr(decision, "profile_id", "") in {"", "disabled"}:
        return None
    return StructuredModelClauseStrategy(decision)


class ExtractionPipeline:
    """Rule facts first, then each registered strategy over the clauses left over.

    One turn passes through this seam four times (memory commit, the fallback ingest,
    entity derivation, shared-story capture), and every one of them asked for the same
    facts. The result is a pure function of the message text and the registered
    strategies, so the repeat runs are cached. That matters more once a strategy needs an
    embedding: four extractions per turn would be four identical provider calls.
    """

    def __init__(self, strategies: Sequence[ClauseStrategy] = (), *, cache_size: int = 32) -> None:
        self._strategies = tuple(strategies)
        self._cache_size = cache_size
        self._cache: dict[str, list[dict[str, Any]]] = {}

    @property
    def strategies(self) -> tuple[str, ...]:
        return tuple(strategy.name for strategy in self._strategies)

    def _remember(self, message: str, facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if len(message) > 4000:
            return facts
        if len(self._cache) >= self._cache_size:
            self._cache.pop(next(iter(self._cache)))
        self._cache[message] = facts
        return [dict(item) for item in facts]

    async def extract(self, message: str) -> list[dict[str, Any]]:
        cached = self._cache.get(message)
        if cached is not None:
            return [dict(item) for item in cached]
        facts: list[dict[str, Any]] = [
            {**item, "confidence": RULE_CONFIDENCE, "extracted_by": "rules"}
            for item in extract_user_assertions(message)
        ]
        seen = {(str(item["predicate"]), str(item["object"])) for item in facts}
        # The objects the rule table claimed, so a proposal about the same thing under a
        # different predicate can be recognised as a contradiction rather than appended.
        # Storage compares timestamps, not confidence, so a low-confidence second opinion
        # that lands after a rule fact would otherwise supersede it: 「我喜欢加班，周末加班」
        # used to leave dislikes/加班 active and likes/加班 superseded.
        rule_objects = {str(item["object"]) for item in facts}
        remaining = unclaimed_clauses(message)
        for strategy in self._strategies:
            if not remaining:
                break
            proposals = await strategy.propose(remaining)
            consumed = {proposal.clause for proposal in proposals}
            for proposal in proposals:
                if proposal.predicate not in _PREDICATE_EMBED:
                    continue
                # The object is re-verified here rather than trusted. A strategy that
                # hands back the whole clause (「我周末一般去跑步」) or a negation would
                # otherwise store a sentence as a fact, and the guard that stops it belongs
                # to the seam, not to each strategy's good manners.
                if residual_span(proposal.object) != proposal.object:
                    continue
                if proposal.predicate not in MULTI_VALUED_PREDICATES:
                    # A single-valued slot (name, lives_in) is a claim the rule table
                    # deliberately declined; a fuzzy span must not fill it in.
                    continue
                key = (proposal.predicate, proposal.object)
                if key in seen or proposal.object in rule_objects:
                    continue
                seen.add(key)
                entry: dict[str, Any] = {
                    "subject": "user",
                    "predicate": proposal.predicate,
                    "object": proposal.object,
                    "confidence": proposal.confidence,
                    "extracted_by": proposal.strategy,
                }
                # Salience must not be a rule-path-only property: 重视度 is part of what
                # the memory layer is for, and a cue sitting inside this very clause is
                # evidence whether or not a frame recognised the fact around it.
                signal = extract_importance_signal(proposal.clause)
                if signal is not None:
                    entry["importance_level"] = int(signal.level)
                    entry["importance_basis"] = signal.basis.value
                facts.append(entry)
            remaining = [clause for clause in remaining if clause not in consumed]
        return self._remember(message, facts)


def semantic_strategy_from_env(
    embedding: EmbeddingClient | None,
    *,
    seeds: dict[str, tuple[str, ...]] | None = None,
) -> SemanticClauseStrategy | None:
    """Build the semantic strategy only when it can be built honestly.

    Three things must all hold: an embedding client exists (a configured provider --
    零 Provider means no call and no candidate, not a guess), the switch is on, and the
    similarity gates have been measured. The last is the one that keeps this returning
    None today, so a machine with any configuration still gets the rules only.

    When a BERT-class model is configured, calibrate SEMANTIC_MIN_COSINE and
    SEMANTIC_MIN_MARGIN against evals/extractor_generality_cn_v1.json -- including its
    abstain cases, which are the ones a wrong predicate damages -- fill both numbers,
    and this starts returning a strategy.
    """

    mode = os.environ.get("SORA_SEMANTIC_EXTRACTION", "").strip().lower()
    if not mode or embedding is None:
        return None
    if SEMANTIC_MIN_COSINE is None or SEMANTIC_MIN_MARGIN is None:
        return None
    return SemanticClauseStrategy(
        embedding,
        seeds=seeds if seeds is not None else _SEMANTIC_SEEDS,
        min_cosine=SEMANTIC_MIN_COSINE,
        min_margin=SEMANTIC_MIN_MARGIN,
    )


__all__ = [
    "RULE_CONFIDENCE",
    "SEMANTIC_CONFIDENCE_CEILING",
    "SEMANTIC_MIN_COSINE",
    "SEMANTIC_MIN_MARGIN",
    "STRUCTURED_CONFIDENCE_CEILING",
    "STRUCTURED_MIN_PROBABILITY",
    "ExtractionPipeline",
    "ExtractionProposal",
    "SemanticClauseStrategy",
    "StructuredModelClauseStrategy",
    "predicate_description",
    "semantic_strategy_from_env",
    "structured_strategy_from_env",
]
