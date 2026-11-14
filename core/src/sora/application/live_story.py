# 直播情节（live-presence G7）：一场直播里发生过的事，写进既有的经历表。
#
# 她需要能回答「上一场直播发生了什么」。回合历史答不了这个问题：它是逐字回放，
# 而「第 3 轮开场说过什么」「第一次收到 raid」是事件级的摘要。
#
# 三条纪律：
#
# * **走既有的 episodes 表**，不新建一张。经历表已经有证据链接、关闭状态与提示词
#   消费点（open_episodes），另起一张会让「她经历过什么」有两个来源。
# * **每条都带证据。** 没有证据的经历是编出来的：写入之前先落一条 evidence，再把
#   它的 id 作为引用。Reflection 与断言的既有纪律在这里同样适用。
# * **同一件事只写一次。** 节目单每轮都会重新进入开场段，重复写会让经历表被同一句
#   标题灌满。用轮次编号做幂等键。
#
# 默认关：没有 SORA_CADENCE=stage 就不写。陪伴没有「一场直播」这个概念。

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

#: 情节标题的长度上限。它是被读回提示词的一句话，与经历表的标题同量级。
MAX_TITLE_CHARS = 60
#: 一个轮次里最多记几件显著事件。更多不会让她更清楚，只会灌满经历表。
MAX_EVENTS_PER_CYCLE = 5


class LiveStory:
    """把一轮直播里的段落与显著事件写成经历。"""

    def __init__(
        self,
        episodes: Any,
        cognition: Any,
        *,
        enabled: bool,
    ) -> None:
        self._episodes = episodes
        self._cognition = cognition
        self._enabled = enabled
        #: 已经写过的轮次。内存里就够：重启之后重写一次不会造成两份不同的经历。
        self._written: set[str] = set()
        self.counters = {"written": 0, "skipped": 0, "failed": 0}

    @property
    def enabled(self) -> bool:
        return self._enabled

    async def note_segment(
        self,
        *,
        cycle: int,
        segment_id: str,
        title: str,
        goal: str,
        now: str,
    ) -> dict[str, Any] | None:
        """记下「这一轮进入了这一段」。同一轮同一段只写一次。"""

        if not self._enabled:
            return None
        key = f"segment:{cycle}:{segment_id}"
        if key in self._written:
            self.counters["skipped"] += 1
            return None
        headline = f"第 {cycle + 1} 轮 · {title}"[:MAX_TITLE_CHARS]
        return await self._write(key=key, headline=headline, body=goal, now=now)

    async def note_event(
        self,
        *,
        cycle: int,
        kind: str,
        detail: str,
        now: str,
    ) -> dict[str, Any] | None:
        """记一件显著事件（第一次收到 raid、游戏胜利、唱完一首歌）。"""

        if not self._enabled:
            return None
        key = f"event:{cycle}:{kind}:{detail}"
        if key in self._written:
            self.counters["skipped"] += 1
            return None
        if sum(1 for item in self._written if item.startswith(f"event:{cycle}:")) >= (
            MAX_EVENTS_PER_CYCLE
        ):
            # 一轮里的事件太多时先停下：一个灌满经历表的轮次读起来与什么都没记一样。
            self.counters["skipped"] += 1
            return None
        headline = f"第 {cycle + 1} 轮 · {detail}"[:MAX_TITLE_CHARS]
        return await self._write(key=key, headline=headline, body=kind, now=now)

    async def _write(
        self, *, key: str, headline: str, body: str, now: str
    ) -> dict[str, Any] | None:
        """先落证据，再用它的 id 建经历。任何一步失败都不留半条。"""

        try:
            evidence_id = await self._cognition.append_evidence(
                content=f"{headline}：{body}".strip(),
                source="live-story",
                kind="live_event",
                occurred_at=now,
            )
            # 正文走 summary 参数：create_episode_on 把它写进 subjective_summary，
            # 客观 summary 那一列留空——它是经历自身归纳的产物，不由这里覆盖。
            episode = await self._episodes.create_episode(
                title=headline,
                evidence_refs=[f"evidence:{evidence_id}"],
                summary=body,
            )
        except Exception as exc:  # noqa: BLE001 - 记情节失败不该影响直播
            self.counters["failed"] += 1
            logger.warning("live story write failed: %s", type(exc).__name__)
            return None
        self._written.add(key)
        self.counters["written"] += 1
        return episode

    def status(self) -> dict[str, Any]:
        return {"enabled": self._enabled, "counters": dict(self.counters)}
