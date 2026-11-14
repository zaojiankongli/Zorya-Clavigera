# 播出推进（live-presence G5）：让节目单的分段变成 OBS 的场景。
#
# 切场景需要一个「现在在哪一段」的读数，而它只由节目单给出。这一层是两者之间唯一
# 的连接点——节目单不知道 OBS 存在，OBS 控制不知道节目单存在，两边都只跟这里说话。
#
# 三条纪律：
#
# * **副作用型生产者。** 它不产出候选，只把事情做成。挂在既有的生产者注册表上，
#   与感知周期驱动同一种形状：心跳来调，它自己判断该不该动。
# * **只在 stage 下存在。** 陪伴没有节目单，也就没有场景可切。
# * **失败不抛。** OBS 没开、场景不存在、连接断了，都只让「场景没切」发生。

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


class BroadcastSync:
    """把节目单的当前分段同步成 OBS 的场景。"""

    def __init__(self, programme: Any, controller: Any) -> None:
        self._programme = programme
        self._controller = controller
        #: 上一次真的切过的分段种类。与 controller 自己的 _current_scene 分开：
        #: 那个是 OBS 承认的场景名，这个是「我上一次为哪个分段切过」——两者在
        #: 场景名被用户改过之后会不同，混用会让它以为已经切过了。
        self._last_kind: str | None = None
        self.counters = {"checks": 0, "switched": 0, "failed": 0}

    async def step(self, *, now: Any) -> dict[str, Any]:
        """一次推进：读当前分段，必要时切场景。不抛。"""

        self.counters["checks"] += 1
        if not getattr(self._controller, "connected", False):
            return {"ok": False, "reason": "not_connected"}
        try:
            view = self._programme.current(now)
        except Exception:  # noqa: BLE001 - 读不到就不切
            self.counters["failed"] += 1
            logger.warning("broadcast sync: programme read failed", exc_info=True)
            return {"ok": False, "reason": "programme_unavailable"}
        kind = view.segment.kind
        if kind == self._last_kind:
            return {"ok": True, "reason": "unchanged", "kind": kind}
        try:
            result = await self._controller.switch_scene(kind)
        except Exception:  # noqa: BLE001 - 切不了场景不影响直播
            self.counters["failed"] += 1
            logger.warning("broadcast sync: switch failed", exc_info=True)
            return {"ok": False, "reason": "switch_failed", "kind": kind}
        if not result.get("ok"):
            self.counters["failed"] += 1
            return {
                "ok": False,
                "reason": str(result.get("error") or "switch_failed"),
                "kind": kind,
            }
        self._last_kind = kind
        self.counters["switched"] += 1
        return {"ok": True, "reason": "switched", "kind": kind, "scene": result.get("scene")}

    def status(self) -> dict[str, Any]:
        return {"kind": self._last_kind, "counters": dict(self.counters)}
