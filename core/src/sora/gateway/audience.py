"""观众消息池（live-presence R4）：有界、内存、永不写库。

直播间的消息与「用户说的话」是两种东西。用户说的话会进事实库、会变成记忆；
观众的话只在这一个会话里存在，用来决定「现在值不值得回应一句」，然后随进程
一起消失。这个边界不是优化，是产品纪律：docs/spec/value-policy-v1.md 的
隐私条款管的是那个坐在电脑前的人，不是一屋子路人。

因此这里没有表、没有迁移、没有保留策略——一个固定长度的环，满了就丢最旧的。
"""

from __future__ import annotations

import re
import time
from collections import deque
from dataclasses import dataclass
from typing import Any

#: 一个观众文本的长度上下限。太短的多半是「1」「？」这类噪声；太长的进不了
#: 一句台词，也会把候选池的窗口挤满。
MIN_CHARS = 2
MAX_CHARS = 200

#: 环形缓冲的容量与「最近」窗口。窗口是候选的时间范围，容量是内存上限。
POOL_SIZE = 200
WINDOW_S = 120.0

#: 单个发送者的速率上限：一分钟六条。刷屏的人不该占满整个候选窗口。
PER_SENDER_MAX = 6
PER_SENDER_WINDOW_S = 60.0

#: 纯表情/纯标点的判定：一个中文字、字母或数字都没有。
_MEANINGFUL = re.compile(r"[0-9A-Za-z\u4e00-\u9fff]")
#: 链接与「看主页」这类引流文本。直播弹幕里最常见的一类噪声。
_LINK = re.compile(r"(https?://|www\.|\bvx\b|加微信|看主页)", re.IGNORECASE)
#: 像问题的句子。不是分类器，只是一张封闭的线索表——判错的代价是多问一句
#: 或者少问一句，不是记错事实。
_QUESTION_MARKS = ("？", "?")
_QUESTION_WORDS = ("吗", "什么", "怎么", "为什么", "是不是", "能不能", "多少", "哪个")


#: 直播平台的结构化事件，封闭集合。它们与普通弹幕走同一个池，但优先级不同：
#: 订阅、打赏、raid 是「这一分钟值得说一句」的信号，普通弹幕是「有人在说话」。
EVENT_KINDS: tuple[str, ...] = ("subscription", "cheer", "follow", "raid")


@dataclass(frozen=True, slots=True)
class AudienceMessage:
    platform: str
    room: str
    sender: str
    text: str
    received_at: float
    #: 结构化事件种类；普通弹幕为空串。判定读 `stats` 与候选排序都按它分层。
    event: str = ""


@dataclass(frozen=True, slots=True)
class AudienceCandidate:
    text: str
    sender: str
    received_at: float
    score: float
    reason: str


class AudiencePool:
    """有界的、内存里的、从不写库的观众消息池。计数看 stats()。"""

    def __init__(
        self,
        *,
        size: int = POOL_SIZE,
        window_s: float = WINDOW_S,
        per_sender_max: int = PER_SENDER_MAX,
        per_sender_window_s: float = PER_SENDER_WINDOW_S,
        clock: Any | None = None,
    ) -> None:
        if size <= 0 or window_s <= 0 or per_sender_max <= 0 or per_sender_window_s <= 0:
            raise ValueError("audience pool limits must be positive")
        self._messages: deque[AudienceMessage] = deque(maxlen=size)
        self._window_s = window_s
        self._per_sender_max = per_sender_max
        self._per_sender_window_s = per_sender_window_s
        self._clock = clock or time.monotonic
        self.counters = {
            "accepted": 0,
            "duplicate": 0,
            "too_short": 0,
            "too_long": 0,
            "unreadable": 0,
            "link": 0,
            "sender_flood": 0,
            "evicted": 0,
            "unknown_event": 0,
        }

    def ingest(
        self,
        *,
        platform: str,
        room: str,
        sender: str,
        text: str,
        event: str = "",
        now: float | None = None,
    ) -> str:
        """收一条观众消息（或一条结构化事件），返回一个封闭的判定。

        事件跳过长度与噪声过滤：订阅提醒与 raid 通知的正文短，且平台已经替我们
        确认过它是真事。它们的种类仍然必须在 `EVENT_KINDS` 里——一个没声明的
        事件名会让候选排序与统计读到一个不存在的分层。
        """

        moment = self._clock() if now is None else now
        body = text.strip()
        if event:
            if event not in EVENT_KINDS:
                self.counters["unknown_event"] += 1
                return "unknown_event"
            if not body:
                self.counters["unreadable"] += 1
                return "unreadable"
            self._append(
                platform=platform, room=room, sender=sender, body=body,
                moment=moment, event=event,
            )
            return "accepted"
        if len(body) < MIN_CHARS:
            self.counters["too_short"] += 1
            return "too_short"
        if len(body) > MAX_CHARS:
            self.counters["too_long"] += 1
            return "too_long"
        if _MEANINGFUL.search(body) is None:
            self.counters["unreadable"] += 1
            return "unreadable"
        if _LINK.search(body) is not None:
            self.counters["link"] += 1
            return "link"
        recent = self.recent(now=moment)
        if any(item.sender == sender and item.text == body for item in recent):
            self.counters["duplicate"] += 1
            return "duplicate"
        sent_by_sender = sum(
            1
            for item in self._messages
            if item.sender == sender and moment - item.received_at <= self._per_sender_window_s
        )
        if sent_by_sender >= self._per_sender_max:
            self.counters["sender_flood"] += 1
            return "sender_flood"
        self._append(
            platform=platform, room=room, sender=sender, body=body,
            moment=moment, event="",
        )
        return "accepted"

    def _append(
        self,
        *,
        platform: str,
        room: str,
        sender: str,
        body: str,
        moment: float,
        event: str,
    ) -> None:
        if len(self._messages) == self._messages.maxlen:
            self.counters["evicted"] += 1
        self._messages.append(
            AudienceMessage(
                platform=platform,
                room=room,
                sender=sender,
                text=body,
                received_at=moment,
                event=event,
            )
        )
        self.counters["accepted"] += 1

    def recent(
        self, *, now: float | None = None, window_s: float | None = None
    ) -> list[AudienceMessage]:
        moment = self._clock() if now is None else now
        span = self._window_s if window_s is None else window_s
        return [item for item in self._messages if moment - item.received_at <= span]

    def candidate(
        self,
        *,
        now: float | None = None,
        returning: Any | None = None,
    ) -> AudienceCandidate | None:
        """值得回应的那一条，或者没有问题时返回 None。

        ``returning`` 是一个可选的判定函数 ``(platform, sender) -> bool``：它说这个人
        以前来过。回头的人排在新面孔之前——这是「欢迎回来」与「你是谁」的区别，也
        正是观众识别唯一被用到的地方。判定是同步的，因为池不查库：调用方把答案带进来。

        问题优先于陈述；同类里最新的优先。这是规则，模型不参与判定：可以被争论，
        而且便宜到每个 tick 都能跑。
        """

        moment = self._clock() if now is None else now
        best: AudienceCandidate | None = None
        for item in self.recent(now=moment):
            # 结构化事件优先于普通弹幕：订阅与 raid 是「这一分钟值得说一句」的
            # 信号，普通问题只是「有人在说话」。同类里仍然最新的优先。
            if item.event:
                reason = f"audience.event.{item.event}"
                # 事件的基准分高于任何弹幕候选（弹幕上限是 1.0）。
                score = 2.0 + 1.0 / (1.0 + max(0.0, moment - item.received_at) / 30.0)
            elif _looks_like_question(item.text):
                reason = "audience.question"
                score = 1.0 / (1.0 + max(0.0, moment - item.received_at) / 30.0)
            else:
                continue
            # 回头观众提权（G7）：同一个分数区间里，来过的人先被回应。
            # 加 0.5 而不是翻倍：它压过新面孔，但不越过结构化事件（2.0 起）。
            if returning is not None and returning(item.platform, item.sender):
                score += 0.5
                reason = f"{reason}.returning"
            if best is None or score > best.score:
                best = AudienceCandidate(
                    text=item.text,
                    sender=item.sender,
                    received_at=item.received_at,
                    score=score,
                    reason=reason,
                )
        return best

    def stats(self, *, now: float | None = None) -> dict[str, Any]:
        moment = self._clock() if now is None else now
        recent = self.recent(now=moment)
        senders = {item.sender for item in recent}
        events: dict[str, int] = {}
        for item in recent:
            if item.event:
                events[item.event] = events.get(item.event, 0) + 1
        return {
            "held": len(self._messages),
            "recent": len(recent),
            "senders": len(senders),
            "window_s": self._window_s,
            "events": events,
            "counters": dict(self.counters),
        }

    def consume(self, candidate: AudienceCandidate) -> bool:
        """Remove the message a candidate came from, so it is answered once.

        Identity is (sender, text, received_at): the same viewer may ask the
        same thing again tomorrow and that is a new question.
        """

        for index, item in enumerate(self._messages):
            if (
                item.sender == candidate.sender
                and item.text == candidate.text
                and item.received_at == candidate.received_at
            ):
                del self._messages[index]
                return True
        return False

    def clear(self) -> None:
        """丢掉手上所有消息。观众通道关闭时调用。"""

        self._messages.clear()




#: 节奏档到池规模（容量, 窗口秒数）。直播面对的是几千人的弹幕，陪伴面对的是
#: 几个人的群聊：同一份池子用同一组数会让其中一边要么塞满要么空着。
POOL_SHAPES: dict[str, tuple[int, float]] = {
    "companion": (POOL_SIZE, WINDOW_S),
    "stage": (2000, 60.0),
}


def pool_for_cadence(cadence_name: str, *, clock: Any | None = None) -> AudiencePool:
    """按节奏档给一个有界池。未知档位退回陪伴档——与节奏策略同一条纪律。"""

    size, window_s = POOL_SHAPES.get(cadence_name, POOL_SHAPES["companion"])
    return AudiencePool(size=size, window_s=window_s, clock=clock)


def empty_status() -> dict[str, Any]:
    """The status shape of a pool that never received anything.

    One source for "no audience data": the disabled gateway and a fresh pool must
    describe the same keys, or a caller reading ``["counters"]`` has to branch on
    which one it got.
    """

    return AudiencePool(clock=lambda: 0.0).stats(now=0.0)


def _looks_like_question(text: str) -> bool:
    if any(mark in text for mark in _QUESTION_MARKS):
        return True
    return any(word in text for word in _QUESTION_WORDS)
