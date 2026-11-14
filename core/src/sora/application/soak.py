from __future__ import annotations

import math
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sora.application.audience_speaker import AudienceReplyPolicy, AudienceSpeaker
from sora.application.programme import ProgrammeRunner
from sora.application.pulse import PresencePulse
from sora.gateway.audience import POOL_SIZE, AudiencePool


class _SoakClock:
    """只往前走的手动时钟。soak 不等待真实时间。"""

    def __init__(self, start: datetime) -> None:
        self._now = start

    def now(self) -> datetime:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now = self._now + timedelta(seconds=seconds)


class _SoakRuns:
    def __init__(self) -> None:
        self.busy = False

    def has_active_run(self) -> bool:
        return self.busy


@dataclass(frozen=True, slots=True)
class SoakReport:
    hours: float
    steps: int
    wall_ms: int
    audience: dict[str, Any]
    speaker: dict[str, Any]
    pulse: dict[str, Any]
    programme: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "hours": self.hours,
            "steps": self.steps,
            "wall_ms": self.wall_ms,
            "audience": self.audience,
            "speaker": self.speaker,
            "pulse": self.pulse,
            "programme": self.programme,
        }


async def run_soak(hours: float = 8.0, *, step_s: float = 5.0) -> SoakReport:
    """把长时间在场的几个长驻结构跑一遍，检查它们不会越跑越长。

    这里量的是「结构性增长」：观众池有没有超出容量、回答次数有没有超过当天上限、
    脉冲的计数与轮次对不对得上、节目单的轮次算得准不准。真实的内存与句柄读数
    由脚本侧采样，这两类读数分开报告。
    """

    if not math.isfinite(hours) or not math.isfinite(step_s):
        raise ValueError("soak hours and step must be finite")
    if hours <= 0 or step_s <= 0:
        raise ValueError("soak hours and step must be positive")
    steps = int(hours * 3600 / step_s)
    started = time.perf_counter()
    start = datetime(2026, 11, 12, 8, 0, tzinfo=UTC)
    clock = _SoakClock(start)
    runs = _SoakRuns()

    pool = AudiencePool(clock=lambda: clock.now().timestamp())

    async def _answer(_candidate: Any) -> bool:
        return True

    speaker = AudienceSpeaker(
        pool=pool,
        answer=_answer,
        runs=runs,
        policy=AudienceReplyPolicy(min_gap_s=20.0, daily_cap=120),
        clock=clock,
    )
    ready_calls = {"n": 0}

    async def _ready() -> dict[str, Any] | None:
        # 每 41 次里放行一次：让 fired 与 skipped_gap 这两条记账路径真的被压到，
        # 而不是恒为 0 的常量。
        ready_calls["n"] += 1
        return {"initiative_id": "soak"} if ready_calls["n"] % 41 == 0 else None

    pulse = PresencePulse(runs=runs, on_ready=_ready, policy=_pulse_policy(), clock=clock)
    programme = ProgrammeRunner(clock=clock)

    attempts = 0
    held_max = 0
    segments_seen: set[str] = set()
    for step in range(steps):
        # 每 97 步里有 3 步当作「一个回合在飞」：让 run_in_flight 分支被压到。
        runs.busy = (step % 97) < 3
        # 每 10 秒一条观众消息，发送者在 7 个人之间轮换。
        if step % 2 == 0:
            now_ts = clock.now().timestamp()
            sender = f"viewer-{step % 7}"
            reason = pool.ingest(
                platform="onebot",
                room="soak",
                sender=sender,
                text=f"第{step}个问题是什么？",
                now=now_ts,
            )
            if reason == "accepted":
                attempts += 1
        verdict = await speaker.tick_once()
        assert verdict in {
            "answered",
            "no_question",
            "run_in_flight",
            "too_soon",
            "daily_cap",
            "failed",
        }
        pulse_verdict = await pulse.tick_once()
        assert pulse_verdict in {"spoke", "quiet", "too_soon", "run_in_flight"}
        view = programme.current()
        segments_seen.add(view.segment.segment_id)
        held = pool.stats(now=clock.now().timestamp())["held"]
        held_max = max(held_max, held)
        assert held <= POOL_SIZE, "观众池超出容量"
        clock.advance(step_s)

    wall_ms = int((time.perf_counter() - started) * 1000)
    # 每一次 tick 都只产生一个判定，计数必须对得上；对不上说明有分支绕过了记账。
    assert sum(speaker.counters.values()) == steps, speaker.counters
    assert pulse.state.ticks == steps, pulse.state
    assert pulse.state.skipped_busy + pulse.state.skipped_gap + pulse.state.fired <= steps
    # 天数按本地日历算：回答额度是本地日重置的，用 hours // 24 会在 20 小时这种
    # 跨度上算少一天（08:00 起跑，20 小时跨两个自然日）。
    start_local = start.astimezone()
    end_local = (start + timedelta(seconds=steps * step_s)).astimezone()
    days = max(1, (end_local.date() - start_local.date()).days + 1)
    assert speaker.counters["answered"] <= 120 * days, speaker.counters
    return SoakReport(
        hours=hours,
        steps=steps,
        wall_ms=wall_ms,
        audience={
            "attempts": attempts,
            "held_max": held_max,
            "capacity": POOL_SIZE,
            "counters": dict(pool.counters),
        },
        speaker={
            "answered": speaker.counters["answered"],
            "counters": dict(speaker.counters),
        },
        pulse={
            "ticks": pulse.state.ticks,
            "skipped_busy": pulse.state.skipped_busy,
            "skipped_gap": pulse.state.skipped_gap,
            "fired": pulse.state.fired,
        },
        programme={
            "cycles": programme.current().cycles,
            "segments_seen": sorted(segments_seen),
        },
    )


def _pulse_policy():
    from sora.application.cadence import STAGE

    return STAGE
