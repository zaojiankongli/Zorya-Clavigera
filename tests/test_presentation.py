from __future__ import annotations

import pytest

from sora.presence.presentation import default_presentation


def test_default_presentation() -> None:
    s = default_presentation()
    assert s.emotion == "neutral"
    assert s.motion == "idle"
    assert s.lip_sync["active"] is False


def test_apply_patch_merge() -> None:
    s = default_presentation()
    s2 = s.apply_patch({"emotion": "happy", "lip_sync": {"active": True, "level": 0.6}})
    assert s2.emotion == "happy"
    assert s2.expression == "neutral"
    assert s2.lip_sync["level"] == 0.6
    s3 = s2.apply_patch({"expression": "smile"})
    assert s3.emotion == "happy"
    assert s3.expression == "smile"


def test_apply_patch_clamps() -> None:
    s = default_presentation()
    s2 = s.apply_patch({"gaze": {"x": 5, "y": -2}, "lip_sync": {"level": 2}})
    assert s2.gaze["x"] == 1.0
    assert s2.gaze["y"] == -1.0
    assert s2.lip_sync["level"] == 1.0


def test_apply_patch_rejects_unknown() -> None:
    s = default_presentation()
    with pytest.raises(ValueError):
        s.apply_patch({"emotion": "rage"})
    with pytest.raises(ValueError):
        s.apply_patch({"motion": "backflip"})


@pytest.mark.parametrize(
    "patch",
    [
        {"gaze": "center"},
        {"gaze": {"x": None}},
        {"gaze": {"x": "abc"}},
        {"gaze": {"y": True}},
        {"lip_sync": "loud"},
        {"lip_sync": {"level": None}},
        {"lip_sync": {"level": "high"}},
        {"listen": "yes"},
    ],
)
def test_malformed_payloads_raise_value_error(patch: dict) -> None:
    """畸形载荷必须落进 ValueError：调用方只捕这一种。

    TypeError/AttributeError 冒到 IPC 层会变成未处理错误，而不是一条
    presentation_error —— 一个坏客户端能借此把错误处理绕过去。
    """

    s = default_presentation()
    with pytest.raises(ValueError):
        s.apply_patch(patch)


def test_reset_payload_shape() -> None:
    p = default_presentation(renderer="stub").to_payload()
    assert set(p) >= {"emotion", "expression", "motion", "gaze", "lip_sync", "listen", "renderer"}
