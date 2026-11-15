from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sora.gateway.audience import AudiencePool
from sora.ports.clock import Clock, SystemClock

logger = logging.getLogger(__name__)

#: 回答观众问题的节奏。默认是关的：一个装了 QQ 群的桌面陪伴，不该在没人要求的时候
#: 开始回答陌生人的话。开关是 SORA_AUDIENCE=answer。
DEFAULT_POLL_INTERVAL_S = 0.5
DEFAULT_MIN_GAP_S = 20.0
DEFAULT_DAILY_CAP = 120

#: 同一条问题连续答不出来几次之后放弃它。没有这个上限，一条坏问题会在
#: poll_interval_s（默认半秒）的节奏上一直重试，把整条回答链路压满。
DEFAULT_MAX_FAILURES = 3


@dataclass(frozen=True, slots=True)
class AudienceReplyPolicy:
    poll_interval_s: float = DEFAULT_POLL_INTERVAL_S
    min_gap_s: float = DEFAULT_MIN_GAP_S
    daily_cap: int = DEFAULT_DAILY_CAP

    def __post_init__(self) -> None:
        if self.poll_interval_s <= 0 or self.min_gap_s < 0 or self.daily_cap <= 0:
            raise ValueError("audience reply limits must be positive")


def audience_policy_from_env(
    env: Mapping[str, str] | None = None,
) -> AudienceReplyPolicy | None:
    """None means off. Only the literal value "answer" turns it on.

    一个安静的数据产品不该因为「用户装过群聊适配器」就开始对外说话：
    打开它必须是一次明确的声明。
    """

    raw = (os.environ if env is None else env).get("SORA_AUDIENCE", "").strip().lower()
    return AudienceReplyPolicy() if raw == "answer" else None


class AudienceSpeaker:
    """回答观众的问题：一次只答一个，答完把它从池子里取走。

    它不生成文字，也不碰数据库：真正的回答走 runs.send，与用户发一条消息是同一条
    链路。这一层只决定「现在答不答」以及「答完不再答同一条」。
    """

    def __init__(
        self,
        *,
        pool: AudiencePool,
        answer: Any,
        runs: Any,
        policy: AudienceReplyPolicy,
        clock: Clock | None = None,
        #: 回头观众的判定（G7）：(platform, sender) -> bool。None 表示没有观众识别，
        #: 候选排序回到「事件优先、问题次之、新的优先」。
        returning: Any | None = None,
    ) -> None:
        # policy 没有默认值：构造一个 speaker 就是一次「开始回答观众」的声明。
        # 给它一个默认值等于让忘记传参的调用方悄悄对外说话。
        self._pool = pool
        self._returning = returning
        self._answer = answer
        self._runs = runs
        self._policy = policy
        self._clock = clock or SystemClock()
        # tick_once 的「检查—再执行」必须整段占住：两个并发调用都能通过同样的
        # 前置检查，于是同一条问题被答两次、当天上限被击穿。
        self._lock = asyncio.Lock()
        self._consecutive_failures = 0
        self._last_answered_at: datetime | None = None
        self._day: str | None = None
        self._answered_today = 0
        self.counters = {
            "answered": 0,
            "no_question": 0,
            "run_in_flight": 0,
            "too_soon": 0,
            "daily_cap": 0,
            "failed": 0,
            "given_up": 0,
        }

    @property
    def policy(self) -> AudienceReplyPolicy:
        return self._policy

    async def tick_once(self) -> str:
        """返回一个封闭的判定。调用之间互斥。"""

        async with self._lock:
            return await self._evaluate()

    async def _evaluate(self) -> str:
        now = self._clock.now().astimezone()
        day = now.date().isoformat()
        if self._day != day:
            self._day = day
            self._answered_today = 0
        if self._runs.has_active_run():
            self.counters["run_in_flight"] += 1
            return "run_in_flight"
        if self._answered_today >= self._policy.daily_cap:
            self.counters["daily_cap"] += 1
            return "daily_cap"
        if self._last_answered_at is not None:
            gap = (now - self._last_answered_at).total_seconds()
            if gap < self._policy.min_gap_s:
                self.counters["too_soon"] += 1
                return "too_soon"
        candidate = self._pool.candidate(returning=self._returning)
        if candidate is None:
            self.counters["no_question"] += 1
            return "no_question"
        try:
            ok = await self._answer(candidate)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 答一次崩了与答不出来同样处理
            # 不折算成失败的话，这条问题会在 poll_interval_s 的节奏上一直重来，
            # 而且计数上看不出任何东西。
            logger.warning("audience answer raised", exc_info=True)
            ok = False
        if not ok:
            self.counters["failed"] += 1
            self._consecutive_failures += 1
            if self._consecutive_failures >= DEFAULT_MAX_FAILURES:
                # 一条问题反复答不出来就放弃它：否则它会按轮询节奏一直重试。
                self._pool.consume(candidate)
                self.counters["given_up"] += 1
                self._consecutive_failures = 0
            return "failed"
        # 只有真的开出去了才取走候选：回答失败时问题还留在池子里，下一轮重试。
        self._pool.consume(candidate)
        self._consecutive_failures = 0
        self._last_answered_at = now
        self._answered_today += 1
        self.counters["answered"] += 1
        return "answered"

    async def run(self) -> None:
        while True:
            await asyncio.sleep(self._policy.poll_interval_s)
            try:
                await self.tick_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - 一次失败不该停掉整个循环
                logger.warning("audience speaker tick failed", exc_info=True)

    def stats(self) -> dict[str, Any]:
        return {
            "enabled": True,
            "min_gap_s": self._policy.min_gap_s,
            "daily_cap": self._policy.daily_cap,
            "answered_today": self._answered_today,
            "counters": dict(self.counters),
        }
