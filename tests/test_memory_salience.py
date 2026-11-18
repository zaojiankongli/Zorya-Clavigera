from __future__ import annotations

from sora.memory.contract import MemoryCandidate
from sora.memory.salience import (
    BUFFER_THRESHOLD,
    EVIDENCE_THRESHOLD,
    REMEMBER_THRESHOLD,
    SalienceFactors,
    bucket,
    factors_from_candidate,
    score,
)


def _candidate(narrative: str, *, kind: str = "fact", confidence: float = 0.5):
    return MemoryCandidate(
        type=kind,
        scope="private",
        privacy="private",
        claim={
            "subject": "用户",
            "predicate": "说",
            "object": narrative,
            "value": narrative,
        },
        narrative=narrative,
        source="test",
        confidence=confidence,
    )


def test_thresholds_are_ordered() -> None:
    assert EVIDENCE_THRESHOLD < BUFFER_THRESHOLD < REMEMBER_THRESHOLD


def test_a_plain_fact_stays_at_the_evidence_level() -> None:
    level = bucket(score(factors_from_candidate(_candidate("用户住在这里"))))
    assert level == "evidence"


def test_an_emotional_statement_reaches_the_buffer_level() -> None:
    level = bucket(
        score(factors_from_candidate(_candidate("我今天很难过", confidence=0.9)))
    )
    assert level in {"buffer", "remember"}


def test_routine_content_scores_below_a_plain_fact() -> None:
    plain = score(factors_from_candidate(_candidate("用户住在这里")))
    routine = score(factors_from_candidate(_candidate("又是照常的一天")))
    assert routine < plain


def test_the_drop_level_is_reachable() -> None:
    """低分必须真能落到 drop，否则这条守卫永远不成立。"""

    level = bucket(score(SalienceFactors()))
    assert level == "drop"
