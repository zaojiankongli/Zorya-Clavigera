# 她此刻在讲什么的线程（live-presence G9）。
#
# 直播里一个话题要能跨好几分钟、跨好几轮对话延续下去：她在第 3 分钟提出的问题，
# 第 7 分钟还要记得；她讲过的要点重复三遍，观众会听出来。回合历史能给出原始记录，
# 但那是逐字回放，不是「我讲到哪儿了」。
#
# 这个对象是活的状态，不写进数据库：线程是当下的谈资，不是关于这个人的记录。
# 进程重启就忘掉，与观众池、在场读数同一条纪律。
#
# 两重有界：
#   * 要点最多 MAX_POINTS 条，超了丢最旧的一条；
#   * 整条线程在 MAX_AGE 之后不再进提示词——一场直播中途换了话题，旧线程不该
#     继续影响此刻的说话。
#
# 写入面只有她自己的工具（capability/topic_tool.py），读取面只有提示词贡献者。
# 没有第三个入口，所以「她在讲什么」不会有两个作者。

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sora.ports.clock import Clock, SystemClock

#: 一条线程最多保留几个要点。更多要点不会让她讲得更好，只会挤占提示词预算。
MAX_POINTS = 6
#: 话题标题的长度上限。一句台词的长度，不是一段摘要。
MAX_TOPIC_CHARS = 80
#: 单个要点的长度上限。
MAX_POINT_CHARS = 120
#: 未决问题的长度上限。
MAX_QUESTION_CHARS = 120
#: 超过这个时间没有被更新，线程不再进提示词。
MAX_AGE = timedelta(minutes=90)


@dataclass(frozen=True, slots=True)
class TopicLine:
    """一条话题线程的只读快照。"""

    topic: str
    points: tuple[str, ...]
    question: str | None
    started_at: datetime
    updated_at: datetime

    def age(self, now: datetime) -> timedelta:
        return now - self.updated_at


@dataclass(slots=True)
class _State:
    topic: str = ""
    points: list[str] = field(default_factory=list)
    question: str | None = None
    started_at: datetime | None = None
    updated_at: datetime | None = None


def _clean(value: str, *, limit: int, field_name: str) -> str:
    text = " ".join(str(value).split())
    if not text:
        raise ValueError(f"{field_name} must not be blank")
    if len(text) > limit:
        raise ValueError(f"{field_name} must be at most {limit} characters")
    return text


class TopicThread:
    """她此刻在讲的话题，带要点与一个未决问题。"""

    def __init__(self, clock: Clock | None = None) -> None:
        self._clock = clock or SystemClock()
        self._state = _State()

    def note(
        self,
        *,
        topic: str | None = None,
        point: str | None = None,
        question: str | None = None,
        clear: bool = False,
    ) -> dict[str, Any]:
        """更新线程，返回更新后的状态视图。

        topic 换了话题就从零开始：旧的要点不属于新话题，留着只会让她在新话题里
        复述上一个话题的内容。clear 与她决定放下这个话题同义。
        """

        now = self._clock.now()
        if clear:
            self._state = _State()
            return self.status()
        if topic is not None:
            started = _clean(topic, limit=MAX_TOPIC_CHARS, field_name="topic")
            if started != self._state.topic:
                self._state = _State(topic=started, started_at=now)
        if point is not None:
            if not self._state.topic:
                raise ValueError("a point needs a topic first")
            text = _clean(point, limit=MAX_POINT_CHARS, field_name="point")
            if text not in self._state.points:
                self._state.points.append(text)
                if len(self._state.points) > MAX_POINTS:
                    self._state.points.pop(0)
        if question is not None:
            if not self._state.topic:
                raise ValueError("a question needs a topic first")
            self._state.question = _clean(
                question, limit=MAX_QUESTION_CHARS, field_name="question"
            )
        if self._state.topic:
            self._state.updated_at = now
            if self._state.started_at is None:
                self._state.started_at = now
        return self.status()

    def current(self, now: datetime | None = None) -> TopicLine | None:
        """当前线程；没有、或者已经过期，就返回 None。"""

        moment = now or self._clock.now()
        state = self._state
        if not state.topic or state.updated_at is None or state.started_at is None:
            return None
        if moment - state.updated_at > MAX_AGE:
            return None
        return TopicLine(
            topic=state.topic,
            points=tuple(state.points),
            question=state.question,
            started_at=state.started_at,
            updated_at=state.updated_at,
        )

    def render(self, now: datetime | None = None) -> str | None:
        """给提示词用的一段话；没有可说的线程时返回 None。"""

        line = self.current(now)
        if line is None:
            return None
        parts = [f"你这一段在讲：{line.topic}。"]
        if line.points:
            parts.append("已经讲到的要点：" + "；".join(line.points) + "。")
        if line.question:
            parts.append(f"你还没问完的问题：{line.question}。")
        parts.append("接着讲，不要把这几个要点重讲一遍。")
        return "".join(parts)

    def status(self, now: datetime | None = None) -> dict[str, Any]:
        """诊断面读的投影：数量与年龄，不带正文以外的判断。"""

        moment = now or self._clock.now()
        line = self.current(moment)
        if line is None:
            return {"active": False, "points": 0, "has_question": False}
        return {
            "active": True,
            "topic": line.topic,
            "points": len(line.points),
            "has_question": line.question is not None,
            "age_s": round(line.age(moment).total_seconds(), 1),
        }
