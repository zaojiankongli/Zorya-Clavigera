"""规格 §6：默认感知只用用户输入与明确分享的内容；窗口可见不等于「你在工作」。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCREEN = REPO / "core" / "src" / "sora" / "presence" / "screen.py"
PERCEPTION = REPO / "core" / "src" / "sora" / "application" / "perception.py"


def test_the_presence_signal_records_visibility_only() -> None:
    """它只回答「这扇窗连续可见多久」，不判断人在做什么。"""

    source = SCREEN.read_text(encoding="utf-8")
    for word in ("keyboard", "mouse", "screenshot", "keystroke"):
        assert word not in source, f"在场信号读了不该读的东西：{word}"
    assert "不落库" in source
    assert "STALE_AFTER" in source


def test_the_presence_signal_is_live_state_not_a_record() -> None:
    """在场是活信号：类里只有内存字段，没有建表语句。"""

    source = SCREEN.read_text(encoding="utf-8")
    assert "CREATE TABLE" not in source
    assert "self._since: dict[str, datetime] = {}" in source
    assert "self._seen: dict[str, datetime] = {}" in source


def test_screen_capture_is_off_unless_declared() -> None:
    """连续抓屏默认关闭，且只认一个明确取值。"""

    source = PERCEPTION.read_text(encoding="utf-8")
    assert 'env.get("SORA_PERCEPTION", "")' in source
    assert "_TRUTHY" in source


def test_an_observation_carries_its_time_and_stops_counting_when_stale() -> None:
    """观察带时间，过期不再算现在（细节用例在 test_perception）。"""

    source = PERCEPTION.read_text(encoding="utf-8")
    assert "MAX_AGE = timedelta(minutes=3)" in source
    perception_test = (REPO / "tests" / "test_perception.py").read_text(
        encoding="utf-8"
    )
    assert "test_a_stale_observation_stops_counting" in perception_test
