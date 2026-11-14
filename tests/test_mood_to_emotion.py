# G8：心情到语义情绪的映射。
#
# 情绪是两个维度的产物，不是一条从高到低的线。只看愉悦度会让「兴奋」与「满足」
# 都变成 happy、让「窘迫」与「难过」都变成 sad——而 R6 加的那四个词正是为了把这些
# 区分开。这一组把七种取值逐一钉住。

from __future__ import annotations

import pytest

from sora.cognition.emotion import presentation_from_mood
from sora.presence.presentation import EMOTIONS


def test_no_mood_contributes_nothing() -> None:
    assert presentation_from_mood(None) is None


def test_a_high_valence_high_arousal_mood_is_excited() -> None:
    assert presentation_from_mood({"valence": 0.8, "arousal": 0.9}) == "excited"


def test_a_high_valence_calm_mood_is_happy() -> None:
    assert presentation_from_mood({"valence": 0.5, "arousal": 0.2}) == "happy"


def test_a_neutral_valence_high_arousal_mood_is_amused() -> None:
    assert presentation_from_mood({"valence": 0.1, "arousal": 0.8}) == "amused"


def test_a_neutral_mood_stays_neutral() -> None:
    assert presentation_from_mood({"valence": 0.1, "arousal": 0.3}) == "neutral"


def test_a_low_valence_high_arousal_mood_is_confused_not_sad() -> None:
    """不高兴又激动是困惑。两者在脸上差得很远。"""

    assert presentation_from_mood({"valence": -0.5, "arousal": 0.8}) == "confused"


def test_a_low_valence_mild_mood_is_embarrassed() -> None:
    assert presentation_from_mood({"valence": -0.45, "arousal": 0.2}) == "embarrassed"


def test_a_deeply_low_mood_is_sad() -> None:
    assert presentation_from_mood({"valence": -0.9, "arousal": 0.1}) == "sad"


def test_a_missing_arousal_is_treated_as_calm() -> None:
    # 老调用方只给 valence：缺唤醒度按低处理，落到 happy/sad，与加唤醒度之前一致。
    assert presentation_from_mood({"valence": 0.5}) == "happy"
    assert presentation_from_mood({"valence": -0.9}) == "sad"


def test_every_emotion_it_can_return_is_in_the_vocabulary() -> None:
    """返回的值必须在表现层词表里：不在的话渲染层会静默退到中性。"""

    produced = {
        presentation_from_mood({"valence": 0.8, "arousal": 0.9}),
        presentation_from_mood({"valence": 0.5, "arousal": 0.2}),
        presentation_from_mood({"valence": 0.1, "arousal": 0.8}),
        presentation_from_mood({"valence": 0.1, "arousal": 0.3}),
        presentation_from_mood({"valence": -0.5, "arousal": 0.8}),
        presentation_from_mood({"valence": -0.45, "arousal": 0.2}),
        presentation_from_mood({"valence": -0.9, "arousal": 0.1}),
    }
    assert produced <= EMOTIONS, produced - EMOTIONS


@pytest.mark.parametrize("valence", [-1.0, -0.5, 0.0, 0.5, 1.0])
@pytest.mark.parametrize("arousal", [0.0, 0.5, 1.0])
def test_the_mapping_is_total_over_the_mood_plane(valence: float, arousal: float) -> None:
    """心情平面上的任何一点都要有一个答案，不能落空。"""

    result = presentation_from_mood({"valence": valence, "arousal": arousal})
    assert result in EMOTIONS
