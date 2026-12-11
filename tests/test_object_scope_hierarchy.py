"""Object-scope hierarchy: granularity honesty and explicit-domain tie-break.

Design: docs/compose/spec/object-scope-hierarchy-design-20261009.md.

Two question classes used to fail in opposite directions:

* 「她住哪个小区」 answered with a city-level fact *without admitting the grain*
  -- a granularity lie. The fix never refuses the true fact; it annotates the
  asked level the record does not declare, and the rendered context carries an
  honest qualifier instead.
* 「她喜欢颜色」 tied two readings and was conservatively refused even though the
  user explicitly named a declared domain. The tie-break is narrow: same
  predicate, exactly one scoped reading, and that scope's *declared* query
  markers hit the question. Everything else still refuses.

Every probe below is self-authored and absent from
evals/memory_retrieval_open_cn_v1.json; the E4 near-duplicate scan (upgraded in
test_query_interpretation.py) is replicated here so these probes cannot
silently become dataset neighbors. No probe enters the dataset: pinning
「她住哪个小区 → 北京」 as an expected answer would contract the coarse-grain
limitation into the eval (roadmap forbids it), so the fence below asserts the
neighborhood markers never appear in the dataset at all.
"""

from __future__ import annotations

import difflib
import json
from collections import defaultdict
from pathlib import Path

import pytest

from sora.cognition.interpretation import _TermMatch, _unique
from sora.cognition.object_scope import (
    GRANULARITY_LEVELS,
    GranularityGap,
    GranularityLevel,
    MarkerObjectScope,
    ObjectScopeRegistry,
    granularity_gap,
    granularity_label,
    query_granularity,
)
from sora.cognition.retrieval import _parse_query, facts_for_query
from sora.cognition.store import Assertion
from sora.runtime.context import render_memory_fact

REPO_ROOT = Path(__file__).resolve().parents[1]
DATASET_PATH = REPO_ROOT / "evals" / "memory_retrieval_open_cn_v1.json"
_NEAR_DUP_RATIO = 0.85


# --- held-out probe classes (self-authored, never dataset cases) ------------------

# Class 1: fine question, coarse record. 她住哪个小区 -- the question word 哪个
# binds to 小区, so a human reads the asked level as neighborhood; answering
# with a city is only honest if the grain is admitted. 片区/社区 are the same
# declared fine grain in northern/southern usage.
FINE_QUESTION_PROBES = (
    "她住哪个小区",
    "她住在哪个片区",
    "她一般住在哪个社区",
)

# Class 2: same level. The asked level IS city; a recorded object that carries
# a city marker answers at exactly the asked grain, so no qualifier may appear.
SAME_LEVEL_PROBES = (
    "她住在哪个城市",
    "她落脚在哪个市",
    "她的住址是哪个城市",
)

# Class 3: fine question, fine record. The fixture object 「阳光小区」 carries the
# asked marker itself -- exact grain, no gap, no qualifier.
FINE_RECORD_OBJECT = "阳光小区"

# Class 4: explicit-domain tie-break. 她喜欢颜色 has no interrogative at all,
# yet a human reads 颜色 as the named domain of 喜欢 -- the scoped reading is the
# question being asked, not one of several guesses. 吃的方面 is the declared
# food query marker and narrows the same way.
TIEBREAK_PROBES = (
    ("她喜欢颜色", "color"),
    ("她偏爱什么颜色", "color"),
    ("她在吃的方面喜欢什么", "food"),
)

# Class 5: the tie-break must not widen. No declared domain marker in the
# question -> no scope may be invented; the category reading stays unscoped.
CONSERVATIVE_PROBES = (
    "她喜欢什么",
    "她平常喜欢什么",
    "她喜爱什么",
)


def _fact(key: str, predicate: str, obj: str) -> Assertion:
    return Assertion(
        id=key,
        subject="user",
        predicate=predicate,
        object=obj,
        confidence=1.0,
        status="active",
        source_evidence_id=f"ev-{key}",
        created_at="2026-10-09T01:00:00+00:00",
        updated_at="2026-10-09T01:00:00+00:00",
    )


def _render(object_value: str, gap: GranularityGap | None) -> dict:
    return json.loads(
        render_memory_fact(
            subject="user",
            predicate="lives_in",
            object_value=object_value,
            confidence=1.0,
            source_evidence_id="ev-home",
            recorded_at="2026-10-09T01:00:00+00:00",
            granularity_gap=gap,
        )
    )


# --- granularity: query side -------------------------------------------------------


def test_fine_questions_read_lives_in_at_neighborhood_granularity() -> None:
    for probe in FINE_QUESTION_PROBES:
        parsed = _parse_query(probe)
        assert parsed.predicate == "lives_in", probe
        assert parsed.granularity == "neighborhood", probe


def test_same_level_questions_read_city_granularity() -> None:
    for probe in SAME_LEVEL_PROBES:
        parsed = _parse_query(probe)
        assert parsed.predicate == "lives_in", probe
        assert parsed.granularity == "city", probe


def test_undeclared_predicates_carry_no_granularity() -> None:
    assert _parse_query("她喜欢什么").granularity is None
    # levels are per-predicate: the residence marker in a likes question is inert
    assert query_granularity("likes", "她喜欢哪个小区的人") is None
    assert granularity_gap(None, "她住哪个小区", "北京") is None


def test_granularity_levels_are_declared_fine_to_coarse_and_validated() -> None:
    levels = GRANULARITY_LEVELS["lives_in"]
    assert [level.id for level in levels] == ["neighborhood", "city"]
    with pytest.raises(ValueError):
        GranularityLevel(id=" ", label="x", markers=("a",))
    with pytest.raises(ValueError):
        GranularityLevel(id="x", label="x", markers=())
    with pytest.raises(ValueError):
        GranularityLevel(id="x", label=" ", markers=("a",))
    assert granularity_label("city") == "城市"
    assert granularity_label("neighborhood") == "小区"
    assert granularity_label("no-such-level") is None


# --- granularity: fact side (annotate, never refuse) --------------------------------


def test_a_coarse_fact_is_returned_with_a_gap_not_refused() -> None:
    facts = [_fact("home", "lives_in", "北京")]
    for probe in FINE_QUESTION_PROBES:
        # 不误拒: the true coarse fact still answers...
        assert facts_for_query(probe, list(facts)) == facts, probe
        # ...and the asked level it does not declare is annotated. 北京 declares
        # no level of its own, so the qualifier names no recorded level.
        assert granularity_gap("lives_in", probe, "北京") == GranularityGap(
            "neighborhood"
        ), probe


def test_a_fine_fact_answers_at_the_asked_grain_without_a_gap() -> None:
    facts = [_fact("home", "lives_in", FINE_RECORD_OBJECT)]
    for probe in FINE_QUESTION_PROBES:
        assert facts_for_query(probe, list(facts)) == facts, probe
        assert granularity_gap("lives_in", probe, FINE_RECORD_OBJECT) is None, probe


def test_the_widest_asked_level_never_reports_a_gap() -> None:
    # city is the predicate's widest declared level: there is no coarser level
    # to compare against, so a city question never carries a qualifier.
    assert granularity_gap("lives_in", "她住在哪个城市", "北京市") is None
    assert granularity_gap("lives_in", "她住在哪个城市", "北京") is None
    assert granularity_gap("lives_in", "我住在哪个城市", "杭州") is None
    facts = [_fact("home", "lives_in", "北京")]
    assert facts_for_query("她住在哪个城市", list(facts)) == facts


def test_a_recorded_coarser_level_is_named_without_exaggerating() -> None:
    assert granularity_gap("lives_in", "她住哪个小区", "北京市") == GranularityGap(
        asked_level="neighborhood", recorded_level="city"
    )


def test_city_question_against_finer_recorded_values_stays_silent() -> None:
    assert granularity_gap("lives_in", "我住在哪个城市", "阳光小区") is None
    assert granularity_gap("lives_in", "我住在哪个城市", "幸福社区") is None


def test_the_rendered_fact_carries_the_honest_qualifier() -> None:
    payload = _render("北京", granularity_gap("lives_in", "她住哪个小区", "北京"))
    assert "小区" in payload["g"], "the qualifier must name the asked level"
    assert "如实" in payload["g"], "the qualifier must instruct honesty"
    assert "记录值没有声明层级" in payload["g"]
    assert "记录粒度" not in payload["g"]
    city_record = _render(
        "北京市", granularity_gap("lives_in", "她住哪个小区", "北京市")
    )
    assert "记录只到『城市』级" in city_record["g"]
    assert "未记录到『小区』级" in city_record["g"]
    assert "记录粒度" not in city_record["g"]
    # no gap -> byte-shape of the fact line is unchanged (no g field at all)
    assert "g" not in _render("阳光小区", None)


# --- tie-break: explicit domain wins, everything else still refuses -----------------


def _tie(*items: _TermMatch) -> dict[tuple[str, str | None], _TermMatch]:
    return {(item.predicate, item.object_scope): item for item in items}


def test_tiebreak_probes_read_the_declared_domain_offline() -> None:
    for probe, scope in TIEBREAK_PROBES:
        parsed = _parse_query(probe)
        assert parsed.predicate == "likes", probe
        assert parsed.object_scope == scope, probe


def test_the_scoped_fact_answers_and_the_unscoped_category_does_not_widen() -> None:
    facts = [_fact("likes-blue", "likes", "蓝色"), _fact("likes-coffee", "likes", "咖啡")]
    assert facts_for_query("她喜欢颜色", list(facts)) == [facts[0]]
    # The food marker table is incompletely declared, so its scope never deletes
    # a fact: every like answers and a food-marked object only ranks first.
    assert facts_for_query("她在吃的方面喜欢什么", list(facts)) == facts
    food = [_fact("likes-hotpot", "likes", "火锅")]
    assert facts_for_query("她在吃的方面喜欢什么", list(food)) == food
    for probe in CONSERVATIVE_PROBES:
        parsed = _parse_query(probe)
        assert parsed.predicate == "likes", probe
        assert parsed.object_scope is None, probe
        # no marker -> no domain filter: every like still answers
        assert facts_for_query(probe, list(facts)) == facts, probe


def test_tie_break_needs_an_explicit_marker_hit_not_just_a_scoped_reading() -> None:
    tied = _tie(
        _TermMatch(predicate="likes", object_scope=None, covered=2),
        _TermMatch(predicate="likes", object_scope="color", covered=2),
    )
    # declared marker hits the question -> the scoped reading is what was asked
    assert _unique(tied, "", "她喜欢颜色").object_scope == "color"
    # identical tie, question without the marker -> refusal stands verbatim
    assert _unique(tied, "", "她喜欢") is None


def test_tie_break_stays_refused_across_predicates_and_multiple_scopes() -> None:
    cross = _tie(
        _TermMatch(predicate="likes", object_scope=None, covered=2),
        _TermMatch(predicate="dislikes", object_scope=None, covered=2),
    )
    assert _unique(cross, "", "她喜欢颜色") is None
    multi = _tie(
        _TermMatch(predicate="likes", object_scope=None, covered=2),
        _TermMatch(predicate="likes", object_scope="color", covered=2),
        _TermMatch(predicate="likes", object_scope="food", covered=2),
    )
    assert _unique(multi, "", "她喜欢颜色") is None


def test_tie_break_uses_the_declared_registry_not_a_prototype_id() -> None:
    # A scope whose declared query markers do NOT hit the question keeps the
    # refusal even though its prototype term did -- the decision is the
    # registry's applies_to_query, never a prototype identity (M14).
    registry = ObjectScopeRegistry.from_scopes(
        (
            MarkerObjectScope(
                id="color",
                markers=("蓝",),
                query_markers=("颜色",),
                predicate_ids=("likes",),
            ),
        )
    )
    tied = _tie(
        _TermMatch(predicate="likes", object_scope=None, covered=2),
        _TermMatch(predicate="likes", object_scope="color", covered=2),
    )
    assert _unique(tied, "", "她喜欢色彩", registry=registry) is None
    assert (
        _unique(tied, "", "她喜欢颜色", registry=registry).object_scope == "color"
    )
    # a wrong-predicate scope declaration never fires
    strict = ObjectScopeRegistry.from_scopes(
        (
            MarkerObjectScope(
                id="color",
                markers=("蓝",),
                query_markers=("颜色",),
                predicate_ids=("dislikes",),
            ),
        )
    )
    assert _unique(tied, "", "她喜欢颜色", registry=strict) is None


def test_a_residual_still_refuses_before_any_tie_break() -> None:
    tied = _tie(
        _TermMatch(predicate="likes", object_scope=None, covered=2),
        _TermMatch(predicate="likes", object_scope="color", covered=2),
    )
    assert _unique(tied, "饮料", "她喜欢什么颜色的饮料") is None


# --- dataset fences ------------------------------------------------------------------


def _reading_triple(form: str) -> tuple[str | None, str | None, str | None]:
    parsed = _parse_query(form)
    return (parsed.subject, parsed.predicate, parsed.object_scope)


def _dataset_queries() -> list[str]:
    payload = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    assert payload["dataset_id"] == "sora-memory-retrieval-open-cn-v1"
    return [case["query"] for case in payload["cases"]]


def test_hierarchy_probes_are_not_dataset_near_duplicates() -> None:
    """E4 applied to this file's own probes (same scan as test_query_interpretation)."""

    dataset = _dataset_queries()
    probes = [
        *FINE_QUESTION_PROBES,
        *SAME_LEVEL_PROBES,
        *(probe for probe, _ in TIEBREAK_PROBES),
        *CONSERVATIVE_PROBES,
    ]
    assert not set(probes).intersection(dataset)
    by_triple: dict[tuple, list[str]] = defaultdict(list)
    for case_query in dataset:
        by_triple[_reading_triple(case_query)].append(case_query)
    offenders = [
        (probe, case_query)
        for probe in probes
        for case_query in by_triple.get(_reading_triple(probe), ())
        if difflib.SequenceMatcher(None, probe, case_query).ratio() >= _NEAR_DUP_RATIO
    ]
    assert offenders == []


def test_neighborhood_probes_never_enter_the_dataset() -> None:
    """A fine-question/coarse-answer contract in the eval would freeze the limit."""

    text = DATASET_PATH.read_text(encoding="utf-8")
    for marker in GRANULARITY_LEVELS["lives_in"][0].markers:
        assert marker not in text, marker
