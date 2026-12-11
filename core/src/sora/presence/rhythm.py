# 学习式作息（Persisto Mate/Gatebox 借题，调研 §3 第 2 条）。
#
# 从本机真实交互时间戳学习用户的活跃相位：最近 28 天用户消息按本地小时
# 分布，最长的一段连续安静小时就是用户的休息谷。她在这个谷里不主动
# 开口（不猜测用户在不在电脑前——这是用户自己的时间戳教她的）。
#
# 无表读取投影（EnergyStore 同一纪律）：messages 已经是事实库，28 天
# 小时分布是一次有界查询，永远当前，不需要第二份持久状态。
# 「关机不等于睡眠」：Core 关停期间没有任何状态推进；重启后相位由
# 当前时间 + 学到的分布现算，不假装她睡了一觉。

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.ports.clock import Clock, SystemClock
from sora.presence.temporal import LocalClock, _as_datetime

logger = logging.getLogger(__name__)

#: 学习窗口与数据充分性门槛（预先注册，是代码的属性）。
WINDOW_DAYS = 28
MIN_MESSAGES = 20
MIN_ACTIVE_DAYS = 5
#: 休息谷至少这么长（小时）才成立。
VALLEY_MIN_HOURS = 4
#: 小时计数不超过峰值的 5%（至少 1 条）算安静小时。
_VALLEY_PEAK_SHARE = 0.05
#: 单次读取的消息上限。
_READ_LIMIT = 5000

PHASE_UNKNOWN = "unknown"
PHASE_ACTIVE = "active"
PHASE_VALLEY = "valley"


def consolidation_due(phase: str, last_day: str | None, today: str) -> bool:
    """空闲谷巩固的每日节流：只在休息谷里、每个本地日最多一次。"""

    return phase == PHASE_VALLEY and last_day != today


@dataclass(frozen=True, slots=True)
class RhythmProfile:
    sufficient: bool
    total_messages: int
    active_days: int
    #: 休息谷的本地小时区间 [start, end)，end 可绕回（如 23 → 6）。
    valley_start: int | None
    valley_end: int | None

    def contains_hour(self, hour: int) -> bool:
        if self.valley_start is None or self.valley_end is None:
            return False
        if self.valley_start <= self.valley_end:
            return self.valley_start <= hour < self.valley_end
        return hour >= self.valley_start or hour < self.valley_end


def _longest_valley(valley: list[bool]) -> tuple[int, int] | None:
    """24 小时环形数组上最长的连续安静段；全安静或全活跃都没有谷。"""

    if all(valley) or not any(valley):
        return None
    anchor = next(i for i, v in enumerate(valley) if not v)
    best_len = 0
    best_start = 0
    run_len = 0
    run_start = 0
    for offset in range(1, 25):
        hour = (anchor + offset) % 24
        if valley[hour]:
            if run_len == 0:
                run_start = hour
            run_len += 1
            if run_len > best_len:
                best_len = run_len
                best_start = run_start
        else:
            run_len = 0
    if best_len < VALLEY_MIN_HOURS:
        return None
    return best_start, (best_start + best_len) % 24


class UserRhythm:
    """用户活跃相位的学习读取面（无表，messages 的投影）。

    相位以天为尺度变化：两个调用方（开口 tick、生活泵）各自每 60 秒读一次，
    同一秒内会做两份完全相同的 5000 行扫描。短 TTL 缓存（5 分钟）把读放大
    压掉，而不改变「相位按天演化」的事实。
    """

    #: profile 结果的复用窗口；相位以天为尺度演化，5 分钟内的重读没有信息量。
    PROFILE_TTL_S = 300.0

    def __init__(
        self,
        engine: AsyncEngine,
        *,
        clock: Clock | None = None,
        local_clock: Any | None = None,
    ) -> None:
        self._engine = engine
        self._clock = clock or SystemClock()
        self._local_clock = local_clock or LocalClock()
        # 缓存条目带学习窗口的起点（按小时取整）：TTL 只说明「现在还新鲜」，
        # 窗口起点变了（跨小时、跨日本地日）样本就不同，必须重算。取整到小时
        # 才让 5 分钟的 TTL 真正生效——按秒比较时只有同一秒内的两次调用相等，
        # 两个 60 秒的调用方一旦跨秒就各自重付一次全窗口扫描。
        self._cached: tuple[float, str, RhythmProfile] | None = None

    async def profile(self, now: datetime | None = None) -> RhythmProfile:
        moment = now or self._clock.now()
        now_mono = time.monotonic()
        window_since = (
            (moment.astimezone(UTC) - timedelta(days=WINDOW_DAYS))
            .replace(minute=0, second=0, microsecond=0)
            .isoformat()
        )
        if self._cached is not None:
            cached_at, cached_since, cached_profile = self._cached
            if (
                now_mono - cached_at < self.PROFILE_TTL_S
                and cached_since == window_since
            ):
                return cached_profile
        # 窗口下界归一到 UTC：created_at 全仓按 UTC ISO 字符串写进 TEXT 列，
        # 字符串比较只认同一偏移。调用方给的 now 可能带本机偏移（+08:00），
        # 直接相减会让窗口边界漂移一整个时区。下界按整秒取，`>=` 因此含整个
        # 边界秒： 排在 '.' 之前，无微秒的「...:00+00:00」比同秒带微秒
        # 的行小，`>=` 把它连同那一秒的所有行一起收进窗口。
        since = window_since
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT created_at FROM messages
                        WHERE role = 'user' AND turn_origin IS NULL
                          AND created_at >= :since
                        ORDER BY created_at DESC LIMIT :lim
                        """
                    ),
                    {"since": since, "lim": _READ_LIMIT},
                )
            ).scalars().all()
        hours = [0] * 24
        days: set[str] = set()
        skipped = 0
        for stamp in rows:
            # 一条读不出来的时间戳不该让整次聚合失败：`messages` 会跨备份与升级
            # 存活，而两个调用方都用 `except Exception` 兜住，抛出去的结果是休息谷
            # 判定永久静默失效，日志里连原因都没有。
            moment = _as_datetime(str(stamp))
            if moment is None:
                skipped += 1
                continue
            local = self._local_clock.to_local(moment)
            hours[local.hour] += 1
            days.add(local.date().isoformat())
        total = len(rows)
        if skipped:
            # 这些行仍计入 total（时间戳坏掉是数据问题，不该把消息数也抹掉），
            # 但它们没进任何时段：休息谷的分布会因此偏，所以要指出来有几条。
            logger.warning(
                "rhythm: %d message timestamp(s) unreadable; left out of the hour histogram",
                skipped,
            )

        sufficient = total >= MIN_MESSAGES and len(days) >= MIN_ACTIVE_DAYS
        valley_start: int | None = None
        valley_end: int | None = None
        peak = max(hours)
        if sufficient and peak > 0:
            threshold = max(1, int(peak * _VALLEY_PEAK_SHARE))
            window = _longest_valley([count <= threshold for count in hours])
            if window is not None:
                valley_start, valley_end = window
        computed = RhythmProfile(
            sufficient=sufficient,
            total_messages=total,
            active_days=len(days),
            valley_start=valley_start,
            valley_end=valley_end,
        )
        self._cached = (now_mono, window_since, computed)
        return computed

    async def phase(self, now: datetime | None = None) -> str:
        moment = now or self._clock.now()
        profile = await self.profile(moment)
        if not profile.sufficient:
            return PHASE_UNKNOWN
        hour = self._local_clock.to_local(moment).hour
        return PHASE_VALLEY if profile.contains_hour(hour) else PHASE_ACTIVE