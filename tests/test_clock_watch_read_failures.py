"""存下来的时钟观察读不出来时要留警告：这一次就查不出时区变没变了。"""

from __future__ import annotations

import logging

from sora.presence.clock_watch import ClockObservation


def test_a_corrupt_stored_observation_is_logged(caplog) -> None:
    """坏掉的旧观察仍然当作「没有上一次」（启动能继续），但日志里看得到。"""

    with caplog.at_level(logging.WARNING):
        unreadable = ClockObservation.from_json("{not json")
        missing_fields = ClockObservation.from_json('{"utc": "2026-01-01T00:00:00"}')

    assert unreadable is None and missing_fields is None
    assert caplog.text.count("clock watch: stored observation") == 2
