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

from sora.cognition.encoding import extract_user_assertions, residual_span, unclaimed_clauses
from sora.cognition.predicates import MULTI_VALUED_PREDICATES
from sora.cognition.retrieval import _PREDICATE_EMBED  # noqa: SLF001 - the declared inventory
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
    "works_as": (
        "做后端", "写代码", "做设计", "做客服", "当老师", "看数据", "运维",
        "做产品", "画图纸", "跑客户",
    ),
    "sensitive_to": ("花粉", "猫毛", "尘螨", "海鲜", "酒精", "乳糖", "紫外线", "青霉素"),
    "has_pet": ("养猫", "养狗", "一只三花", "仓鼠", "兔子", "鹦鹉", "乌龟"),
    "likes_season": ("春天", "夏天", "秋天", "冬天"),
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


class ExtractionPipeline:
    """Rule facts first, then each registered strategy over the clauses left over."""

    def __init__(self, strategies: Sequence[ClauseStrategy] = ()) -> None:
        self._strategies = tuple(strategies)

    @property
    def strategies(self) -> tuple[str, ...]:
        return tuple(strategy.name for strategy in self._strategies)

    async def extract(self, message: str) -> list[dict[str, Any]]:
        facts: list[dict[str, Any]] = [
            {**item, "confidence": RULE_CONFIDENCE, "extracted_by": "rules"}
            for item in extract_user_assertions(message)
        ]
        seen = {(str(item["predicate"]), str(item["object"])) for item in facts}
        remaining = unclaimed_clauses(message)
        for strategy in self._strategies:
            if not remaining:
                break
            proposals = await strategy.propose(remaining)
            consumed = {proposal.clause for proposal in proposals}
            for proposal in proposals:
                if proposal.predicate not in _PREDICATE_EMBED:
                    continue
                if proposal.predicate not in MULTI_VALUED_PREDICATES:
                    # A single-valued slot (name, lives_in) is a claim the rule table
                    # deliberately declined; a fuzzy span must not fill it in.
                    continue
                key = (proposal.predicate, proposal.object)
                if key in seen:
                    continue
                seen.add(key)
                facts.append(
                    {
                        "subject": "user",
                        "predicate": proposal.predicate,
                        "object": proposal.object,
                        "confidence": proposal.confidence,
                        "extracted_by": proposal.strategy,
                    }
                )
            remaining = [clause for clause in remaining if clause not in consumed]
        return facts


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
    "ExtractionPipeline",
    "ExtractionProposal",
    "SemanticClauseStrategy",
    "semantic_strategy_from_env",
]
