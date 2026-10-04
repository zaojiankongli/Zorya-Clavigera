"""The extraction seam: rules first, semantics only over what the rules abstained on.

These tests drive the pipeline with an injected fake embedding, which is legitimate here
because the question is wiring and gating, not whether similarity works -- and the
similarity question is answered by the dataset gate, not by these. The fixture returns
provider-shaped normalised vectors and records every text it was asked about, because
"the semantic path never sees a clause the rules claimed" is a property that has to be
observed rather than assumed.

Every assertion that expects nothing also states *why* nothing was expected, and the
gate tests come in pairs (same input, one gate lowered) so a stub that always returns
[] cannot pass as a working gate.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

import pytest

from sora.cognition.encoding import (
    extract_user_assertions,
    residual_span,
    unclaimed_clauses,
)
from sora.cognition.extractors import (
    RULE_CONFIDENCE,
    ExtractionPipeline,
    ExtractionProposal,
    SemanticClauseStrategy,
    semantic_strategy_from_env,
)
from sora.cognition.retrieval import _PREDICATE_EMBED  # noqa: SLF001 - the declared inventory
from sora.ports.embedding import DisabledEmbedding

DIM = 6
# Weighted axes, so a clause can be *closer* to one predicate than to another. Pure
# one-hot vectors would tie every seed a clause touches, which cannot express the
# difference between "below the cosine gate" and "tied between two predicates" -- and
# the first version of this fixture did exactly that, hiding the distinction.
VECTOR_SPACE: dict[str, Mapping[int, float]] = {
    "爬山": {0: 1.0},
    "加班": {1: 1.0},
    "花粉": {2: 1.0},
    "做后端": {3: 1.0},
    "杭州": {4: 1.0},
    "偶像歌手是陈绮贞": {0: 1.0},
    "去唱歌": {0: 1.0, 1: 0.2},
    "去跑步": {0: 1.0, 1: 1.0},
}


def _space(
    extra: Mapping[str, Mapping[int, float]] | None = None,
) -> dict[str, Mapping[int, float]]:
    return {**VECTOR_SPACE, **(extra or {})}


class FakeEmbedding:
    """Provider-shaped vectors from a fixed space, plus a record of what it was asked."""

    def __init__(self, table: Mapping[str, Mapping[int, float]]) -> None:
        missing = sorted(set(VECTOR_SPACE) - set(table))
        assert not missing, f"fixture table omits {missing}; those would embed to nothing"
        self._table = dict(table)
        self.asked: list[str] = []

    def _vector(self, text: str) -> list[float] | None:
        self.asked.append(text)
        weights = self._table.get(text)
        if weights is None:
            return None
        vector = [0.0] * DIM
        for axis, weight in weights.items():
            vector[axis] = weight
        norm = math.sqrt(sum(value * value for value in vector))
        return [value / norm for value in vector]

    async def embed(self, text_value: str) -> list[float] | None:
        return self._vector(text_value)

    async def embed_many(self, texts: list[str]) -> list[list[float] | None]:
        return [self._vector(text) for text in texts]

    async def aclose(self) -> None:
        return None


_SEEDS: dict[str, tuple[str, ...]] = {
    "likes": ("爬山",),
    "dislikes": ("加班",),
    "sensitive_to": ("花粉",),
    "works_as": ("做后端",),
}


def _strategy(
    *,
    table: Mapping[str, Mapping[int, float]] | None = None,
    extra_seeds: Mapping[str, tuple[str, ...]] | None = None,
    **gates: float,
) -> SemanticClauseStrategy:
    seeds = dict(_SEEDS)
    seeds.update(extra_seeds or {})
    settings = {"min_cosine": 0.5, "min_margin": 0.1} | gates
    return SemanticClauseStrategy(
        FakeEmbedding(table if table is not None else _space()),
        seeds=seeds,
        **settings,
    )


@pytest.mark.asyncio
async def test_pipeline_without_strategies_is_the_rule_table_verbatim() -> None:
    message = "我叫阿策，我喜欢咖啡。我不太能吃辣。"
    plain = extract_user_assertions(message)
    pipelined = await ExtractionPipeline(()).extract(message)
    assert [item["predicate"] for item in pipelined] == [item["predicate"] for item in plain]
    assert [item["object"] for item in pipelined] == [item["object"] for item in plain]
    assert all(item["confidence"] == RULE_CONFIDENCE for item in pipelined)
    assert all(item["extracted_by"] == "rules" for item in pipelined)


@pytest.mark.asyncio
async def test_the_semantic_path_only_sees_clauses_the_rules_gave_up_on() -> None:
    strategy = _strategy()
    facts = await ExtractionPipeline((strategy,)).extract("我喜欢咖啡。我偶像歌手是陈绮贞。")
    asked = strategy._embedding.asked  # noqa: SLF001 - the point of the test
    assert "喜欢咖啡" not in asked, "a clause the rules claimed was still embedded"
    # Non-vacuity: the seeds were embedded and so was the one clause that needed them.
    assert "爬山" in asked and "偶像歌手是陈绮贞" in asked, asked
    assert any(
        item["predicate"] == "likes" and item["extracted_by"] == "semantic" for item in facts
    ), facts
    assert facts[0]["extracted_by"] == "rules", "rule facts must stay first"


@pytest.mark.asyncio
async def test_a_semantic_guess_never_fills_a_single_valued_slot() -> None:
    residual = residual_span("我在杭州长大")
    assert residual, "the span this test is built on no longer survives stripping"
    strategy = _strategy(
        table=_space({residual: {4: 1.0}}),
        extra_seeds={"lives_in": ("杭州",)},
    )
    facts = await ExtractionPipeline((strategy,)).extract("我在杭州长大。")
    assert residual in strategy._embedding.asked  # noqa: SLF001 - it really was scored
    assert [item["predicate"] for item in facts] == [], facts


@pytest.mark.asyncio
async def test_the_cosine_gate_is_what_stops_a_weak_match() -> None:
    # Same input, one gate lowered: 0.981 against likes and 0.196 against dislikes.
    message = "我去唱歌。"
    assert [
        item["predicate"]
        for item in await ExtractionPipeline((_strategy(min_cosine=0.5),)).extract(message)
    ] == ["likes"]
    assert await ExtractionPipeline((_strategy(min_cosine=0.99),)).extract(message) == []


@pytest.mark.asyncio
async def test_an_equally_good_pair_of_predicates_abstains_even_with_the_margin_gate_off() -> None:
    # 去跑步 sits on the likes and dislikes axes at once. Margin gating alone would still
    # let the sort order pick a winner by predicate name, so ties are refused outright.
    # 我去跑步 must stay rule-abstained for this to test the gate: a habitual adverb
    # (我周末去跑步) would now be claimed by the routine frame before semantics runs.
    message = "我去跑步。"
    assert await ExtractionPipeline((_strategy(min_cosine=0.3),)).extract(message) == []
    assert await ExtractionPipeline(
        (_strategy(min_cosine=0.3, min_margin=0.0),)
    ).extract(message) == []


@pytest.mark.asyncio
async def test_an_unconfigured_embedding_never_scores_a_clause() -> None:
    asked: list[str] = []

    class NoVectors:
        async def embed(self, text_value: str) -> list[float] | None:
            asked.append(text_value)
            return None

        async def embed_many(self, texts: list[str]) -> list[list[float] | None]:
            asked.extend(texts)
            return [None for _ in texts]

        async def aclose(self) -> None:
            return None

    strategy = SemanticClauseStrategy(
        NoVectors(), seeds={"likes": ("爬山",)}, min_cosine=0.5, min_margin=0.1
    )
    facts = await ExtractionPipeline((strategy,)).extract("我偶像歌手是陈绮贞。")
    assert facts == []
    assert "偶像歌手是陈绮贞" not in asked, "seeds failed to embed yet clauses were still scored"


@pytest.mark.asyncio
async def test_disabled_embedding_is_a_candidate_of_zero_not_a_guess() -> None:
    strategy = SemanticClauseStrategy(
        DisabledEmbedding(), seeds={"likes": ("爬山",)}, min_cosine=0.0, min_margin=0.0
    )
    assert await strategy.propose(["去爬山"]) == []


def test_the_semantic_strategy_does_not_activate_while_unmeasured(monkeypatch) -> None:
    """The gates are None until a real model is swept, so nothing can turn this on.

    This pins the honest default: an env var alone must not produce a predicate-guessing
    machine, because the thresholds behind it would be invented.
    """
    monkeypatch.setenv("SORA_SEMANTIC_EXTRACTION", "provider")
    assert semantic_strategy_from_env(_FakeForEnv()) is None


class _FakeForEnv(FakeEmbedding):
    def __init__(self) -> None:
        super().__init__(_space())


def test_seeding_an_undeclared_predicate_is_refused() -> None:
    with pytest.raises(ValueError, match="not declared"):
        SemanticClauseStrategy(
            DisabledEmbedding(),
            seeds={"commutes_by": ("地铁",)},
            min_cosine=0.5,
            min_margin=0.1,
        )


def test_every_seeded_predicate_is_something_the_panel_can_label() -> None:
    """A new predicate in the seed table must already have a Chinese label.

    Otherwise the seam reproduces the exact defect found in the real browser: storage
    accepts the fact and the user reads a raw predicate code.
    """
    from sora.cognition.extractors import _SEMANTIC_SEEDS  # noqa: SLF001 - audited here

    assert set(_SEMANTIC_SEEDS) <= set(_PREDICATE_EMBED)


def test_no_seed_copies_a_span_the_eval_dataset_feeds_it() -> None:
    """Seeds must not be lifted from the sentences they are scored on.

    A seed equal to the residual the dataset produces scores cosine 1.0 by construction,
    which measures the seed list rather than the model. This happened: the local sweep's
    perfect hit on 周末一般去跑步 came from the seed 去跑步.
    """
    import json
    from pathlib import Path

    from sora.cognition.extractors import _SEMANTIC_SEEDS  # noqa: SLF001 - audited here

    dataset = json.loads(
        (Path(__file__).resolve().parents[1] / "evals" / "extractor_generality_cn_v1.json")
        .read_text(encoding="utf-8")
    )
    feeds: set[str] = set()
    for case in dataset["cases"]:
        for clause in unclaimed_clauses(str(case["sentence"])):
            span = residual_span(clause)
            if span:
                feeds.add(span)
    assert feeds, "the dataset stopped producing unclaimed clauses; this test is vacuous"
    overlap = sorted({word for group in _SEMANTIC_SEEDS.values() for word in group} & feeds)
    assert not overlap, f"seed copied from an eval span: {overlap}"


@pytest.mark.asyncio
async def test_a_clause_one_strategy_refused_stays_available_to_the_next() -> None:
    class Recorder:
        name = "second"
        requires_provider = True

        def __init__(self) -> None:
            self.seen: Sequence[str] = ()

        async def propose(self, clauses: Sequence[str]) -> list[object]:
            self.seen = clauses
            return []

    consumed_by_first = Recorder()
    await ExtractionPipeline((_strategy(), consumed_by_first)).extract("我偶像歌手是陈绮贞。")
    assert not consumed_by_first.seen, "the second strategy re-saw a consumed clause"

    refused = Recorder()
    await ExtractionPipeline(
        (_strategy(min_cosine=0.99), refused)
    ).extract("我去跑步。")
    assert list(refused.seen) == ["我去跑步"], "an abstained clause was dropped"


@pytest.mark.asyncio
async def test_guard_rejected_clauses_never_reach_the_semantic_path() -> None:
    """A clause the guards vetoed is not material for a second, fuzzier opinion.

    「我没有养猫」 matches no frame at all (negation sits between 我 and 养), so "the rules
    abstained" is true of it in a way that would be dangerous if it were handed over: the
    only object available is 没有养猫, which states the absence of the fact. Same class:
    a family member's preference, and a clause whose value opens with a duration.

    Checked twice -- once that the seam hands over nothing, and once that even a strategy
    proposing whatever it is given (at confidence 0.99) can produce nothing from these.
    """

    class Recorder:
        name = "recorder"
        requires_provider = True

        def __init__(self) -> None:
            self.seen: Sequence[str] = ()

        async def propose(self, clauses: Sequence[str]) -> list[object]:
            self.seen = clauses
            return []

    class Greedy:
        name = "greedy"
        requires_provider = True

        async def propose(self, clauses: Sequence[str]) -> list[ExtractionProposal]:
            return [
                ExtractionProposal("likes", clause, self.name, 0.99, clause) for clause in clauses
            ]

    denied = (
        "我没有养猫。",
        "我不吃香菜。",

        "我家猫很可爱。",
        "我女儿喜欢跳舞。",
        "我爱人做会计。",
        "我同事喜欢爬山。",
        "我妈妈爱看电视剧。",
    )
    for message in denied:
        recorder = Recorder()
        facts = await ExtractionPipeline((recorder,)).extract(message)
        assert not recorder.seen, f"{message} reached the semantic path as {recorder.seen}"
        assert facts == [], f"{message} produced {facts}"
        greedy = await ExtractionPipeline((Greedy(),)).extract(message)
        assert greedy == [], f"{message} stored via a greedy strategy: {greedy}"


def test_residual_span_refuses_negation_quotes_and_empty_shells() -> None:
    from sora.cognition.encoding import residual_span

    assert residual_span("我没有养猫") is None
    assert residual_span("我不吃香菜") is None
    assert residual_span("去跑步了") == "去跑步"
    assert residual_span("周末一般去跑步") == "去跑步"
    # A quoted span is masked out before extraction; the mask must never become an object.
    assert residual_span("\x00\x00\x00\x00\x00") is None
    assert residual_span("，、。") is None


def test_every_seeded_predicate_can_actually_be_stored_by_the_pipeline() -> None:
    """Seeds for single-valued slots are decoration: the pipeline drops them.

    works_as and likes_season were seeded and could never produce anything, which made
    six seed groups look like four working ones.
    """
    from sora.cognition.extractors import _SEMANTIC_SEEDS  # noqa: SLF001 - audited here
    from sora.cognition.predicates import MULTI_VALUED_PREDICATES

    dead = sorted(set(_SEMANTIC_SEEDS) - set(MULTI_VALUED_PREDICATES))
    assert not dead, f"seeded but never storable: {dead}"


@pytest.mark.asyncio
async def test_a_fuzzier_later_proposal_cannot_retire_an_explicit_statement(tmp_path) -> None:
    """Storage, not just the pipeline, has to hold the line on certainty.

    The user states 喜欢加班 (explicit, confidence 1.0). A derived candidate then claims
    dislikes/加班 at 0.7 in the same turn. Recency alone used to decide the supersede, so
    the explicit fact ended up superseded by the guess.
    """
    from sora.cognition.store import CognitionStore
    from sora.store import apply_migrations, create_engine, dispose_engine

    engine = await create_engine(tmp_path / "certainty.db")
    await apply_migrations(engine)
    try:
        store = CognitionStore(engine)
        first = await store.append_evidence(content="我喜欢加班", source="test")
        second = await store.append_evidence(content="周末加班", source="test")
        explicit = await store.upsert_assertion(
            subject="user",
            predicate="likes",
            object="加班",
            source_evidence_id=first,
            confidence=1.0,
        )
        assert explicit is not None
        guess = await store.upsert_assertion(
            subject="user",
            predicate="dislikes",
            object="加班",
            source_evidence_id=second,
            confidence=0.7,
        )
        active = [a for a in await store.list_active_assertions() if a.object == "加班"]
        assert [a.predicate for a in active] == ["likes"], [
            (a.predicate, a.confidence, a.status) for a in active
        ]
        assert guess is None or guess.status != "active" or not active[0].id != guess.id
    finally:
        await dispose_engine(engine)


@pytest.mark.asyncio
async def test_an_explicit_self_correction_still_overrides_at_equal_confidence(
    tmp_path,
) -> None:
    """The certainty floor must not freeze the record: users change their minds."""
    from sora.cognition.store import CognitionStore
    from sora.store import apply_migrations, create_engine, dispose_engine

    engine = await create_engine(tmp_path / "revision.db")
    await apply_migrations(engine)
    try:
        store = CognitionStore(engine)
        first = await store.append_evidence(content="我喜欢咖啡", source="test")
        second = await store.append_evidence(content="我不喜欢咖啡了", source="test")
        assert await store.upsert_assertion(
            subject="user", predicate="likes", object="咖啡", source_evidence_id=first
        )
        assert await store.upsert_assertion(
            subject="user", predicate="dislikes", object="咖啡", source_evidence_id=second
        )
        active = [a for a in await store.list_active_assertions() if a.object == "咖啡"]
        assert [a.predicate for a in active] == ["dislikes"], active
    finally:
        await dispose_engine(engine)


def test_the_frame_stripper_only_acts_at_the_left_edge() -> None:
    """A cleaner must not delete the very marker the object guard looks for.

    Unanchored alternatives in `_FRAME_HEAD` let re.sub remove a degree adverb from
    anywhere in the residue, so 「我家猫很可爱」 was rewritten into 家猫可爱 and then passed
    the not-a-noun-phrase check. Stripping a leading frame to get 去跑步 is the point;
    silently editing the middle is not.
    """
    from sora.cognition.encoding import residual_span

    assert residual_span("我家猫很可爱") is None
    assert residual_span("我周末一般去跑步") == "去跑步"
    assert residual_span("周末一般去跑步") == "去跑步"
    assert residual_span("我爱人做会计") is None


def test_a_residue_opening_with_another_person_is_not_a_user_fact() -> None:
    """「我女儿喜欢跳舞」 is about the daughter.

    我 marks the clause first-person, which is not the same as the *subject* being the
    user. This is the same expensive direction as reported speech: the companion stores
    somebody else's preference as the user's own.
    """
    from sora.cognition.encoding import _THIRD_PARTY_HEAD, residual_span  # noqa: SLF001

    for clause in ("我女儿喜欢跳舞", "我爱人做会计", "我同事喜欢爬山", "我妈妈爱看电视剧"):
        assert residual_span(clause) is None, clause
    # Negative control: no empty alternation, which would reject everything instead.
    assert not _THIRD_PARTY_HEAD.search("爬山")
    assert not _THIRD_PARTY_HEAD.search("三花")


def test_a_cleft_sentence_is_claimed_rather_than_vetoed() -> None:
    """「我喜欢的歌手是陈绮贞」 used to be neither stored nor offered to semantics.

    The general preference frame captured 的歌手是陈绮贞, the leading-的 guard vetoed it,
    and a veto is excluded from ``unclaimed_clauses`` on purpose -- so the clause fell out
    of both paths. The cleft frame claims it (``claimed``, not ``vetoed``), which is what
    the general frame must not be allowed to do. The no-是 control keeps the frame honest.
    """
    from sora.cognition.encoding import _match_rule  # noqa: SLF001 - the seam's own table

    outcome = _match_rule("我喜欢的歌手是陈绮贞")
    assert outcome.claimed and not outcome.vetoed, outcome
    assert outcome.predicate == "likes" and outcome.value == "陈绮贞"
    assert unclaimed_clauses("我喜欢的歌手是陈绮贞。") == []


@pytest.mark.asyncio
async def test_the_seam_reverifies_an_object_a_strategy_handed_back() -> None:
    """A strategy cannot store a whole clause as an object, however confident it claims."""

    class Sloppy:
        name = "sloppy"
        requires_provider = True

        async def propose(self, clauses: Sequence[str]) -> list[ExtractionProposal]:
            return [
                ExtractionProposal("likes", clause, self.name, 0.99, clause)
                for clause in clauses
            ]

    facts = await ExtractionPipeline((Sloppy(),)).extract("我去跑步。")
    assert facts == [], facts

    tight = _strategy()
    stored = await ExtractionPipeline((tight,)).extract("我偶像歌手是陈绮贞。")
    assert [item["object"] for item in stored] == ["偶像歌手是陈绮贞"], stored
