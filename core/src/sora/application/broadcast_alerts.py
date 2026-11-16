# 播出警报（live-presence G5）：观众池里的结构化事件触发 OBS 的警报源。
#
# 订阅、打赏、关注、raid 是直播里最需要「屏幕上有反应」的四件事。它们在 G3 里已经
# 作为一类事件进了观众池，这一层只做一件事：把新出现的事件变成一次源显隐。
#
# 四条纪律：
#
# * **只处理新事件。** 池是内存的、有窗口，但它会把窗口内的旧事件一直放着。按
#   「平台 + 发送者 + 时刻 + 种类」去重，同一个事件只触发一次。
# * **只处理新鲜的。** 启动时池里可能已经有几十秒前的事件；把历史全播一遍会让屏幕
#   闪成一片。超过 MAX_AGE_S 的事件直接记为已处理，不触发。
# * **自己负责收尾。** 警报源显示之后要自己隐藏：OBS 不知道「这是一个警报」，
#   等它自己消失等于永远不消失。到期由下一次 step 处理。
# * **失败不抛。** OBS 没开、源不存在，都只让「屏幕没有反应」发生。
#
# 时间基准：step 的 now 必须与观众池的 received_at 同一时间轴（池默认单调
# 时钟，装配层传 time.monotonic()）。墙钟纪元秒混进来会让窗口判定把每条
# 事件都当成历史，警报看起来在、实际从不触发。

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

#: 多旧的事件算「历史」，不触发。
MAX_AGE_S = 20.0
#: 警报源显示多久。到期的隐藏由下一次 step 做。
ALERT_VISIBLE_S = 6.0
#: 已处理事件的记忆上限。池本身有界，这个表跟着它的量级走。
SEEN_LIMIT = 512


class BroadcastAlerts:
    """把观众池里的新事件变成 OBS 警报源的显隐。"""

    def __init__(
        self,
        pool: Any,
        controller: Any,
        *,
        source: str = "警报",
        scene: str | None = None,
    ) -> None:
        if not source.strip():
            raise ValueError("an alert needs a source name")
        self._pool = pool
        self._controller = controller
        self._source = source.strip()
        self._scene = scene
        #: 已处理事件的键，先进先出地淘汰。
        self._seen: dict[str, None] = {}
        #: 当前显示中的警报何时该收。
        self._hide_at: float | None = None
        self.counters = {"seen": 0, "fired": 0, "hidden": 0, "failed": 0}

    async def step(self, *, now: float) -> dict[str, Any]:
        """一次推进：收起到期的警报，触发新事件。不抛。"""

        if not getattr(self._controller, "connected", False):
            return {"ok": False, "reason": "not_connected"}
        await self._hide_due(now)
        fired: list[str] = []
        for message in self._pool.recent(now=now):
            if not message.event:
                continue
            key = f"{message.platform}|{message.sender}|{message.received_at}|{message.event}"
            if key in self._seen:
                continue
            self._remember(key)
            self.counters["seen"] += 1
            if now - message.received_at > MAX_AGE_S:
                # 历史事件：记为已处理，但不触发。
                continue
            result = await self._show(now)
            if result.get("ok"):
                fired.append(message.event)
                self.counters["fired"] += 1
            else:
                self.counters["failed"] += 1
        if fired:
            return {"ok": True, "reason": "fired", "events": fired}
        return {"ok": True, "reason": "idle"}

    def _remember(self, key: str) -> None:
        self._seen[key] = None
        while len(self._seen) > SEEN_LIMIT:
            self._seen.pop(next(iter(self._seen)))

    async def _show(self, now: float) -> dict[str, Any]:
        try:
            result = await self._controller.set_source_visible(
                scene=self._scene or "", source=self._source, visible=True
            )
        except Exception:  # noqa: BLE001 - 屏幕没反应不影响直播
            logger.warning("broadcast alert: show failed", exc_info=True)
            return {"ok": False, "reason": "show_failed"}
        if result.get("ok"):
            self._hide_at = now + ALERT_VISIBLE_S
        return result

    async def _hide_due(self, now: float) -> None:
        if self._hide_at is None or now < self._hide_at:
            return
        self._hide_at = None
        try:
            result = await self._controller.set_source_visible(
                scene=self._scene or "", source=self._source, visible=False
            )
        except Exception:  # noqa: BLE001
            logger.warning("broadcast alert: hide failed", exc_info=True)
            self.counters["failed"] += 1
            return
        if result.get("ok"):
            self.counters["hidden"] += 1

    def status(self) -> dict[str, Any]:
        return {
            "source": self._source,
            "visible_until": self._hide_at,
            "counters": dict(self.counters),
        }
