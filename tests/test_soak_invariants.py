# R8 的门禁：八小时连播的模拟 soak。
#
# 检查的是结构性增长：观众池不超容量、回答不超过当天上限、每一次 tick 都只产生
# 一个判定（计数与轮次对得上）、节目单按 145 分钟一轮循环。

from __future__ import annotations

import asyncio

from sora.application.soak import run_soak

HOURS = 8.0
STEP_S = 5.0


def test_eight_hours_of_simulated_presence_stays_bounded() -> None:
    report = asyncio.run(run_soak(HOURS, step_s=STEP_S))
    data = report.to_dict()

    assert data["steps"] == int(HOURS * 3600 / STEP_S)
    # 观众池：容量是上限，八小时之后仍然守着它。
    assert data["audience"]["held_max"] <= data["audience"]["capacity"]
    assert data["audience"]["counters"]["accepted"] > 0
    # 回答：当天上限 120，八小时最多跨两天。
    assert data["speaker"]["answered"] <= 120 * 2
    # 每一次 tick 一个判定，计数必须对得上。
    assert sum(data["speaker"]["counters"].values()) == data["steps"]
    # 节目单 145 分钟一轮，八小时至少走过两轮，六个段落都出现过。
    assert data["programme"]["cycles"] >= 2
    assert data["programme"]["segments_seen"] == [
        "main-1",
        "main-2",
        "open",
        "questions-1",
        "rest",
        "song-1",
    ]


def test_twenty_hours_span_two_local_days() -> None:
    """20 小时从 08:00 起跑一定跨两个自然日：额度上限必须按日历天算，不能按
    hours // 24 算（那会得出一天、把 240 条的回答判成越界）。"""

    data = asyncio.run(run_soak(20.0, step_s=5.0)).to_dict()
    assert data["speaker"]["answered"] == 240
    # 脉冲的两条记账路径都被压到了，不是恒为 0 的常量。
    assert data["pulse"]["fired"] > 0
    assert data["pulse"]["skipped_gap"] > 0
    assert data["pulse"]["skipped_busy"] > 0


def test_the_soak_reports_a_wall_time() -> None:
    """跑得动才算数：报告里必须有真实耗时，不能是算出来的。"""

    report = asyncio.run(run_soak(0.5, step_s=5.0))
    assert report.wall_ms >= 0
    assert report.steps == 360
