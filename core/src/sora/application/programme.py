from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Any

from sora.ports.clock import Clock, SystemClock

#: 每一类段落允许的输出形状。规则是声明值：一段能说几句、能不能主动抛话题、
#: 能不能接观众的问题，都在这里，不散在提示词里。
SEGMENT_RULES: dict[str, dict[str, Any]] = {
    "open": {
        "max_sentences": 2,
        "may_raise_topic": True,
        "takes_audience": False,
        "label": "开场：打个招呼，说清这一段要做什么",
    },
    "talk": {
        "max_sentences": 4,
        "may_raise_topic": True,
        "takes_audience": False,
        "label": "主段：把这一段的话题讲下去",
    },
    "respond": {
        "max_sentences": 2,
        "may_raise_topic": False,
        "takes_audience": True,
        "label": "回应段：只回答观众的问题",
    },
    "break": {
        "max_sentences": 0,
        "may_raise_topic": False,
        "takes_audience": False,
        "label": "休息：不说话",
    },
    "song": {
        # G4：唱歌段。说话静音（说话与唱歌同时出声会互相盖住），但这一段有事发生。
        "max_sentences": 0,
        "may_raise_topic": False,
        "takes_audience": False,
        "label": "歌曲：这一首唱完，中间不说话",
    },
}


@dataclass(frozen=True, slots=True)
class Segment:
    segment_id: str
    title: str
    goal: str
    minutes: float
    kind: str

    def __post_init__(self) -> None:
        if not self.segment_id.strip() or not self.title.strip():
            raise ValueError("segment needs an id and a title")
        if self.minutes <= 0:
            raise ValueError("segment length must be positive")
        if self.kind not in SEGMENT_RULES:
            raise ValueError(f"unknown segment kind: {self.kind}")

    @property
    def rules(self) -> MappingProxyType:
        # 只读视图：规则是声明值，调用方拿到的是同一份 dict 的只读外壳，
        # 改不动它，也就不会有一个调用方把整份节目单的规则改掉。
        return MappingProxyType(SEGMENT_RULES[self.kind])


@dataclass(frozen=True, slots=True)
class Programme:
    segments: tuple[Segment, ...]
    loop: bool = True

    def __post_init__(self) -> None:
        if not self.segments:
            raise ValueError("a programme needs at least one segment")
        ids = [segment.segment_id for segment in self.segments]
        if len(set(ids)) != len(ids):
            raise ValueError("segment ids must be unique")

    @property
    def total_minutes(self) -> float:
        return sum(segment.minutes for segment in self.segments)


@dataclass(frozen=True, slots=True)
class SegmentView:
    segment: Segment
    index: int
    elapsed_s: float
    remaining_s: float
    cycles: int


#: 直播的一种节目单。八小时的长度由循环达到：节目单本身写一轮，跑完从头再来，
#: 所以不需要写八小时的分段，也不会因为写死时长而在第 N 小时空转。
STAGE_PROGRAMME = Programme(
    segments=(
        Segment(
            segment_id="open",
            title="开场",
            goal="打招呼，说清今天这一段要做什么",
            minutes=5,
            kind="open",
        ),
        Segment(
            segment_id="main-1",
            title="主段一",
            goal="把今天准备的第一件事讲完",
            minutes=45,
            kind="talk",
        ),
        Segment(
            segment_id="questions-1",
            title="答疑",
            goal="回答观众的问题",
            minutes=20,
            kind="respond",
        ),
        Segment(
            segment_id="main-2",
            title="主段二",
            goal="第二件事，或者接着第一件往下做",
            minutes=60,
            kind="talk",
        ),
        Segment(
            segment_id="song-1",
            title="歌回",
            goal="唱一首准备好的歌",
            minutes=5,
            kind="song",
        ),
        Segment(
            segment_id="rest",
            title="休息",
            goal="喝水，不说话",
            minutes=10,
            kind="break",
        ),
    ),
    loop=True,
)


class ProgrammeRunner:
    """按时间推进节目单。它只回答「现在是哪一段、还剩多久、这一段允许什么」。

    没有数据库、没有模型调用：节目单是声明，推进是纯时间比较。真正说什么仍然
    由人格与上下文决定，这里只给出这一段允许的形状。
    """

    def __init__(
        self,
        programme: Programme | None = None,
        *,
        clock: Clock | None = None,
        started_at: datetime | None = None,
    ) -> None:
        self._programme = programme or STAGE_PROGRAMME
        self._clock = clock or SystemClock()
        self._started_at = started_at or self._clock.now()

    @property
    def programme(self) -> Programme:
        return self._programme

    def _elapsed_s(self, now: datetime | None = None) -> float:
        moment = now or self._clock.now()
        return max(0.0, (moment - self._started_at).total_seconds())

    def current(self, now: datetime | None = None) -> SegmentView:
        elapsed = self._elapsed_s(now)
        total_s = self._programme.total_minutes * 60.0
        cycles = 0
        offset = elapsed
        if self._programme.loop and total_s > 0:
            cycles = int(offset // total_s)
            offset = offset % total_s
        elif offset >= total_s:
            # 不循环的节目单走完之后停在最后一段，remaining 为 0。
            last = len(self._programme.segments) - 1
            segment = self._programme.segments[last]
            return SegmentView(
                segment=segment,
                index=last,
                elapsed_s=segment.minutes * 60.0,
                remaining_s=0.0,
                cycles=cycles,
            )
        walked = 0.0
        for index, segment in enumerate(self._programme.segments):
            span = segment.minutes * 60.0
            if offset < walked + span:
                return SegmentView(
                    segment=segment,
                    index=index,
                    elapsed_s=offset - walked,
                    remaining_s=walked + span - offset,
                    cycles=cycles,
                )
            walked += span
        last = len(self._programme.segments) - 1
        segment = self._programme.segments[last]
        return SegmentView(
            segment=segment, index=last, elapsed_s=0.0, remaining_s=0.0, cycles=cycles
        )

    def render(self, now: datetime | None = None) -> str:
        """给提示词用的一段话。只描述这一段，不复述整份节目单。"""

        view = self.current(now)
        rules = view.segment.rules
        minutes_left = int(view.remaining_s // 60)
        left_text = (
            "这一段已经结束。"
            if minutes_left <= 0
            else f"这一段还剩大约 {minutes_left} 分钟。"
        )
        parts = [
            f"现在这一段：{view.segment.title}（{rules['label']}）。",
            f"这一段的目的是：{view.segment.goal}。",
            left_text,
        ]
        if rules["max_sentences"] == 0:
            parts.append("这一段的规则：不说话。")
        else:
            parts.append(f"这一段的规则：一次最多 {rules['max_sentences']} 句。")
            if not rules["may_raise_topic"]:
                parts.append("不主动换话题。")
            if rules["takes_audience"]:
                parts.append("观众的问题优先回答。")
        return "".join(parts)

    def status(self, now: datetime | None = None) -> dict[str, Any]:
        view = self.current(now)
        return {
            "segment": view.segment.segment_id,
            "title": view.segment.title,
            "kind": view.segment.kind,
            "index": view.index,
            "total": len(self._programme.segments),
            "elapsed_s": round(view.elapsed_s, 1),
            "remaining_s": round(view.remaining_s, 1),
            "cycles": view.cycles,
        }
