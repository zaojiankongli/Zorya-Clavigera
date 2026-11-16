# 直播情节的驱动（live-presence G7）：节目单的分段边界与显著事件写进经历表。
#
# LiveStory 只回答「怎么写」（证据、幂等、上限）；这一层回答「什么时候写」：
# 每一拍看一眼现在是哪一段，把这一轮进入过的段记下来；观众池里新出现的
# raid 记成一件显著事件。重复的一拍由 LiveStory 的轮次键挡下，这里不另存
# 经历状态。
#
# 只在 stage 节奏下存在：陪伴档没有节目单，装配层不建这个驱动，心跳的
# 生产者解析自然跳过。

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

logger = logging.getLogger(__name__)

#: 值得记成经历的观众事件种类（封闭集合）。raid 是一群人来到直播间，
#: 是差距方案点名的一类显著事件；订阅/打赏/关注是否入经历属内容判断，
#: 与「什么时候算一件值得记的事」同一个问题，另立项。
NOTABLE_EVENT_KINDS: tuple[str, ...] = ("raid",)

#: 已处理事件的记忆上限，与播出警报同量级：池本身有界，这个表跟着它走。
SEEN_LIMIT = 512


class LiveStoryDriver:
    """每一拍把「这一轮进入了哪一段、来了什么显著事件」交给 LiveStory。"""

    def __init__(self, programme: Any, pool: Any, story: Any) -> None:
        self._programme = programme
        self._pool = pool
        self._story = story
        #: 已处理事件的键，先进先出地淘汰。
        self._seen: dict[str, None] = {}

    async def step(self, *, now: datetime) -> dict[str, Any]:
        """一次推进。写不进去由 LiveStory 计数，这里不抛出异常。"""

        view = self._programme.current(now)
        iso = now.astimezone().isoformat()
        written: list[str] = []
        segment = await self._story.note_segment(
            cycle=view.cycles,
            segment_id=view.segment.segment_id,
            title=view.segment.title,
            goal=view.segment.goal,
            now=iso,
        )
        if segment is not None:
            written.append("segment")
        # 池按自己的时钟报最近事件：这里不传 now。节目单的墙钟与池的
        # 单调时间轴是两条轴，混用会让窗口判定全体失效。
        for message in self._pool.recent():
            if message.event not in NOTABLE_EVENT_KINDS:
                continue
            key = (
                f"{message.platform}|{message.sender}|"
                f"{message.received_at}|{message.event}"
            )
            if key in self._seen:
                continue
            self._remember(key)
            episode = await self._story.note_event(
                cycle=view.cycles,
                kind=message.event,
                detail="收到 raid",
                now=iso,
            )
            if episode is not None:
                written.append(message.event)
        return {"written": written}

    def _remember(self, key: str) -> None:
        self._seen[key] = None
        while len(self._seen) > SEEN_LIMIT:
            self._seen.pop(next(iter(self._seen)))


__all__ = ["NOTABLE_EVENT_KINDS", "SEEN_LIMIT", "LiveStoryDriver"]
