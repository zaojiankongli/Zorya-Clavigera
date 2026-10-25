"""会挑「下一次」的测试必须把「现在」钉住（P-179）。

`test_the_daily_hour_survives_a_daylight_saving_change` 在
**2026-10-25 08:00 之后** 红了一次：它用**真的**
「现在」，而 `TemporalRitualStore` 拒绝把下一次排在**过去**。那一天当地 09:00 换算成 UTC 刚好是
00:00（换时区后 +1 小时），于是「现在」越过了它，下一次变成 10-26 —— 断言写的是 10-25。

**这不是产品缺陷，是这个测试在测日历边界**：它想要的是「夏令时那天，下一次仍是当地九点」，而不是
「今天几点跑这套测试」。

本文件钉住这一类：**凡是构造 `TemporalRitualStore` 并断言「下一次」的测试，必须显式传入 `clock`**，
否则它会随日历漂。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"


def test_ritual_tests_pin_their_clock() -> None:
    offenders: list[str] = []
    for path in sorted(TESTS.glob("test_temporal*.py")):
        text = path.read_text(encoding="utf-8")
        if "TemporalRitualStore(" not in text:
            continue
        # Only the files that ASK the store for the next occurrence
        # (ritual_overview) are in scope: test_temporal.py also names scheduled_for,
        # but only as an INPUT to schedule_occurrence, and its assertions are about
        # the real now by design.
        if "ritual_overview(" not in text:
            continue
        for match in re.finditer(r"TemporalRitualStore\(([^)]*)\)", text, re.S):
            args = match.group(1)
            # "local_clock=" must not count as pinning the instant clock.
            if not re.search(r"(?<![_a-zA-Z])clock\s*=", args):
                line = text[: match.start()].count(chr(10)) + 1
                offenders.append(path.name + ":" + str(line))
    assert not offenders, (
        "a test that asks the store for the NEXT occurrence must pin now, or it will"
        " drift with the calendar: " + str(offenders)
    )


def test_the_scanner_can_see_a_store_without_a_clock() -> None:
    """Self-check: the regex above must be able to find the shape it forbids."""

    sample = "store = TemporalRitualStore(engine, local_clock=zone)"
    match = re.search(r"TemporalRitualStore\(([^)]*)\)", sample, re.S)
    assert match is not None
    # local_clock= is NOT pinning the instant clock -- that is the distinction the
    # gate exists for (the first version of this scanner thought it was).
    assert not re.search(r"(?<![_a-zA-Z])clock\s*=", match.group(1))


def test_the_sunrise_test_still_asserts_the_dst_hour() -> None:
    # The fix must not weaken what the test was about: same local hour, 23h apart.
    text = (TESTS / "test_temporal_local_hour.py").read_text(encoding="utf-8")
    assert "assert local.hour == 9" in text
    assert "assert nxt - first == timedelta(hours=23)" in text