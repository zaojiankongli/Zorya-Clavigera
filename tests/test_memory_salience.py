from __future__ import annotations

import pytest

from sora.memory.contract import MemoryCandidate
from sora.memory.salience import (
    BUFFER_THRESHOLD,
    DEFAULT_SALIENCE_WEIGHTS,
    EVIDENCE_THRESHOLD,
    REMEMBER_THRESHOLD,
    SalienceFactors,
    bucket,
    factors_from_candidate,
    load_weights,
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

def test_weights_load_from_the_environment(monkeypatch) -> None:
    monkeypatch.setenv("SORA_SALIENCE_WEIGHTS", '{"user_emphasis": 0.0}')
    weights = load_weights()
    assert weights["user_emphasis"] == 0.0
    assert weights["routine"] == DEFAULT_SALIENCE_WEIGHTS["routine"]


def test_unknown_weight_names_are_rejected(monkeypatch) -> None:
    monkeypatch.setenv("SORA_SALIENCE_WEIGHTS", '{"mystery": 1.0}')
    with pytest.raises(ValueError, match="unknown salience weights"):
        load_weights()


def test_a_zeroed_weight_table_drops_a_plain_fact() -> None:
    zero = {name: 0.0 for name in DEFAULT_SALIENCE_WEIGHTS}
    level = bucket(score(factors_from_candidate(_candidate("用户住在这里")), zero))
    assert level == "drop"
