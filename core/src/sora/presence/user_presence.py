# 手动在场状态（Starlit 借题：用户手动在线状态作为主动性乘数）。
#
# 与屏幕在场（screen.py，自动检测窗口可见性、活的信号、不落库）不同：
# 这是用户自己声明的状态，持久化在 app_meta，Core 重启后仍然有效。
# 不猜测用户在不在电脑前——只有用户显式说「在忙/离开」，主动性才退让。

from __future__ import annotations

import json
import logging

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger(__name__)

#: 闭词汇：未知状态是调用方 bug，就地拒绝。
USER_PRESENCE_STATES: tuple[str, ...] = ("available", "busy", "away")
DEFAULT_STATE = "available"
_STATE_KEY = "user_presence"


def blocks_initiative(status: str) -> bool:
    """busy/away 时自主 tick 不开口；available 不拦。"""

    return status in ("busy", "away")


class UserPresenceStore:
    """用户显式声明的在场状态，app_meta 键值投影。"""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def get(self) -> str:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT value FROM app_meta WHERE key = :k"),
                    {"k": _STATE_KEY},
                )
            ).first()
        if row is None:
            return DEFAULT_STATE
        try:
            data = json.loads(str(row[0]))
        except ValueError:
            # 存下来的声明读不出来，只能退回「有空」——那等于替用户改声明，
            # 所以原值要留在日志里，别让「有空」看起来像他刚说过的话。
            logger.warning(
                "user presence: stored declaration is unreadable (%r); reporting %r",
                row[0],
                DEFAULT_STATE,
                exc_info=True,
            )
            return DEFAULT_STATE
        status = data.get("status") if isinstance(data, dict) else None
        return status if status in USER_PRESENCE_STATES else DEFAULT_STATE

    async def set(self, status: str) -> str:
        if status not in USER_PRESENCE_STATES:
            raise ValueError(f"unknown user presence status: {status}")
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO app_meta (key, value) VALUES (:k, :v) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
                ),
                {"k": _STATE_KEY, "v": json.dumps({"status": status}, ensure_ascii=False)},
            )
        return status