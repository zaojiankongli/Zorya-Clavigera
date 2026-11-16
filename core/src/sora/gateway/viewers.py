# 观众识别（live-presence G7）：她认得回头的人。
#
# 这一层刻意只回答一个问题：「这个人来过几次、怎么称呼」。它不记留言——观众说过的
# 话留在内存池里随进程消失（见 gateway/audience.py 的纪律）。可复原性上的差别很实际：
# 计数与显示名能让她说「欢迎回来」，而一条留言被存下来就等于把一屋子路人的话变成了
# 这个人的记录。
#
# 默认关。打开它是 SORA_AUDIENCE_MEMORY 的一次明确声明：一个装了群聊适配器的桌面
# 陪伴不该因为装过适配器就开始记住陌生人。关着的时候这张表一行都不写。

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text

logger = logging.getLogger(__name__)

#: 显示名的长度上限。它是平台上别人自己填的名字，不该能撑满一行。
MAX_DISPLAY_NAME_CHARS = 64
#: 一次查询最多带回来的观众数。
MAX_KNOWN_VIEWERS = 200

_TRUTHY = frozenset({"1", "true", "yes", "on"})


def audience_memory_enabled(environ: dict[str, str] | None = None) -> bool:
    """是否记住观众。默认关；只有明确的一个取值算打开。"""

    env = os.environ if environ is None else environ
    return env.get("SORA_AUDIENCE_MEMORY", "").strip().lower() in _TRUTHY


@dataclass(frozen=True, slots=True)
class KnownViewer:
    platform: str
    sender: str
    display_name: str
    first_seen_at: str
    last_seen_at: str
    seen_count: int


class ViewerRegistry:
    """观众来过几次。打开时才写，任何时候都能读（关着就是空的）。"""

    def __init__(self, engine: Any, *, enabled: bool) -> None:
        self._engine = engine
        self._enabled = enabled

    @property
    def enabled(self) -> bool:
        return self._enabled

    async def ensure_schema(self) -> None:
        from sora.store.db import ensure_audience_identity_tables

        async with self._engine.begin() as conn:
            await ensure_audience_identity_tables(conn)

    async def note(
        self,
        *,
        platform: str,
        sender: str,
        display_name: str = "",
        now: str,
    ) -> bool:
        """记一次出现。关着时什么都不做，返回 False。"""

        if not self._enabled or not sender.strip():
            return False
        name = " ".join(display_name.split())[:MAX_DISPLAY_NAME_CHARS]
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO audience_identities
                        (platform, sender, display_name, first_seen_at, last_seen_at, seen_count)
                    VALUES (:platform, :sender, :name, :now, :now, 1)
                    ON CONFLICT(platform, sender) DO UPDATE SET
                        last_seen_at = excluded.last_seen_at,
                        seen_count = audience_identities.seen_count + 1,
                        display_name = CASE
                            WHEN excluded.display_name = '' THEN audience_identities.display_name
                            ELSE excluded.display_name
                        END
                    """,
                ),
                {"platform": platform, "sender": sender, "name": name, "now": now},
            )
        return True

    async def known(
        self, *, platform: str, sender: str
    ) -> KnownViewer | None:
        """这个人之前来过吗。给候选排序与「欢迎回来」用。"""

        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT platform, sender, display_name, first_seen_at,
                               last_seen_at, seen_count
                        FROM audience_identities
                        WHERE platform = :platform AND sender = :sender
                        """
                    ),
                    {"platform": platform, "sender": sender},
                )
            ).mappings().first()
        return _viewer(row)

    async def recent(self, *, platform: str, limit: int = MAX_KNOWN_VIEWERS) -> list[KnownViewer]:
        """最近来过的观众，最近的在前。"""

        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT platform, sender, display_name, first_seen_at,
                               last_seen_at, seen_count
                        FROM audience_identities
                        WHERE platform = :platform
                        ORDER BY last_seen_at DESC
                        LIMIT :limit
                        """
                    ),
                    {"platform": platform, "limit": limit},
                )
            ).mappings().all()
        return [viewer for viewer in (_viewer(row) for row in rows) if viewer is not None]

    async def count(self, *, platform: str) -> int:
        async with self._engine.connect() as conn:
            value = (
                await conn.execute(
                    text(
                        "SELECT COUNT(*) FROM audience_identities WHERE platform = :platform"
                    ),
                    {"platform": platform},
                )
            ).scalar_one()
        return int(value or 0)

    def status(self) -> dict[str, Any]:
        """诊断面：只说开没开。人数要查库，不该出现在每次状态读取里。"""

        return {"enabled": self._enabled}


def _viewer(row: Any) -> KnownViewer | None:
    if row is None:
        return None
    return KnownViewer(
        platform=str(row["platform"]),
        sender=str(row["sender"]),
        display_name=str(row["display_name"] or ""),
        first_seen_at=str(row["first_seen_at"]),
        last_seen_at=str(row["last_seen_at"]),
        seen_count=int(row["seen_count"] or 0),
    )


#: 回头观众缓存覆盖的平台。池的候选判定是同步的，答案由装配层读库后喂进去。
RETURNING_PLATFORMS: tuple[str, ...] = ("twitch", "onebot", "qq")


async def returning_pairs(
    viewers: Any, *, platforms: tuple[str, ...] = RETURNING_PLATFORMS
) -> set[tuple[str, str]]:
    """最近来过的观众，读成 (平台, 发送者) 的集合。关着识别时是空集。

    一个平台读失败只影响那个平台：识别是加分项，不该影响回答观众。
    """

    pairs: set[tuple[str, str]] = set()
    if not getattr(viewers, "enabled", False):
        return pairs
    for platform in platforms:
        try:
            recent = await viewers.recent(platform=platform)
        except Exception:  # noqa: BLE001 - 识别坏了不影响回答
            logger.warning("viewer refresh failed for %s", platform, exc_info=True)
            continue
        for item in recent:
            pairs.add((item.platform, item.sender))
    return pairs
