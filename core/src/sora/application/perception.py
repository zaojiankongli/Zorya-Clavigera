# 画面感知循环（live-presence G1）。
#
# 执行器能抓屏之后，「看见画面」与「决定做什么」之间还差一层：谁按什么频率去看、
# 看到的东西放在哪里、谁能读。这一层就是它。
#
# 四条纪律：
#
# * 默认关。没有 SORA_PERCEPTION 明确打开就不抓屏：连续截屏是这台机器上最侵入性
#   的能力，打开它必须是一次声明。
# * 观察有界。只保留最近数条，每条带像素哈希与时刻。同一帧重复抓到不重复记，
#   否则一段静止画面会把整个窗口填满同一条内容。
# * 不写数据库。观察是当下的信号，与观众池、在场读数同一条纪律。进程重启就忘掉。
# * 描述受视觉端口约束。没配置视觉时只记「抓到过一帧、尺寸多少」，不编内容。
#
# 抓取走已有的桌面动作门：截图是需要批准的动作，感知用自己的 action_id 前缀，
# 与模型发起的动作在审计里分得开。

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sora.ports.clock import Clock, SystemClock

logger = logging.getLogger(__name__)

#: 观察窗口：只保留最近几条。更多不会让她更了解画面，只会挤占提示词预算。
MAX_OBSERVATIONS = 5
#: 一条观察最多留多久。超过它的观察不再进提示词。
MAX_AGE = timedelta(minutes=3)
#: 默认抓取间隔（秒）。解说节奏不需要每帧，两秒一次已经够跟上画面变化。
DEFAULT_INTERVAL_S = 2.0

#: 给视觉模型的问句。文本回合那张问的是「图里有什么」，这里问的是「现在在发生
#: 什么」，两件事不该共用一句话。
PERCEPTION_PROMPT = (
    "用一两句话描述这个屏幕上现在正在发生什么：什么程序在前台、画面主体是什么、"
    "有没有正在变化的内容。只说你确实看到的，看不清就说看不清。"
)

_TRUTHY = frozenset({"1", "true", "yes", "on"})


@dataclass(frozen=True, slots=True)
class Observation:
    """一次看见。description 为空表示只抓到了画面而没有描述它的能力。"""

    at: datetime
    digest: str
    width: int
    height: int
    description: str = ""

    def age(self, now: datetime) -> timedelta:
        return now - self.at


@dataclass(slots=True)
class PerceptionState:
    """循环的计数。诊断面读它，别处不写。"""

    captures: int = 0
    described: int = 0
    duplicates: int = 0
    failures: int = 0
    last_error: str = ""


def perception_enabled(environ: dict[str, str] | None = None) -> bool:
    """是否打开连续抓屏。只有明确的一个取值算打开。"""

    import os

    env = os.environ if environ is None else environ
    return env.get("SORA_PERCEPTION", "").strip().lower() in _TRUTHY


class PerceptionLoop:
    """按间隔抓一帧、描述它、把最近的观察留在内存里。"""

    def __init__(
        self,
        gate: Any,
        *,
        vision: Any | None = None,
        clock: Clock | None = None,
        interval_s: float = DEFAULT_INTERVAL_S,
    ) -> None:
        if interval_s <= 0:
            raise ValueError("interval_s must be positive")
        self._gate = gate
        self._vision = vision
        self._clock = clock or SystemClock()
        self._interval_s = interval_s
        self._observations: deque[Observation] = deque(maxlen=MAX_OBSERVATIONS)
        self.state = PerceptionState()
        self._sequence = 0

    @property
    def interval_s(self) -> float:
        return self._interval_s

    @property
    def available(self) -> bool:
        """有没有能抓屏的端口。没有时循环不启动，诊断面也这么写。"""

        return bool(getattr(self._gate, "port_available", False))

    def observations(self, now: datetime | None = None) -> list[Observation]:
        """还在有效期内的观察，最新的在前。"""

        moment = now or self._clock.now()
        fresh = [item for item in self._observations if item.age(moment) <= MAX_AGE]
        return list(reversed(fresh))

    async def capture_once(self) -> Observation | None:
        """抓一帧并（在有视觉时）描述它。返回这一次的观察，没抓到则 None。"""

        if not self.available:
            self.state.last_error = "no_desktop_executor"
            return None
        # action_id 带前缀：感知发起的截图与模型发起的动作在审计里分得开。
        self._sequence += 1
        action = _screenshot_action(f"perception-{self._sequence}")
        result = await self._gate.apply(action, approved=True)
        self.state.captures += 1
        outcome = str(result.get("outcome") or "")
        if outcome != "applied":
            self.state.failures += 1
            self.state.last_error = str(result.get("detail") or outcome)
            return None
        data = result.get("data") or {}
        image_b64 = str(data.get("image_base64") or "")
        width = int(data.get("width") or 0)
        height = int(data.get("height") or 0)
        if not image_b64:
            self.state.failures += 1
            self.state.last_error = "no_image_in_result"
            return None
        digest = _digest(image_b64)
        now = self._clock.now()
        if self._observations and self._observations[-1].digest == digest:
            # 静止画面不重复记：否则一段没变化的桌面会把窗口填满同一条内容。
            self.state.duplicates += 1
            return None
        description = await self._describe(image_b64, str(data.get("media_type") or "image/png"))
        observation = Observation(
            at=now, digest=digest, width=width, height=height, description=description
        )
        self._observations.append(observation)
        return observation

    async def _describe(self, image_b64: str, media_type: str) -> str:
        if self._vision is None:
            return ""
        import base64

        try:
            raw = base64.b64decode(image_b64)
        except (TypeError, ValueError):
            self.state.failures += 1
            self.state.last_error = "image_not_base64"
            return ""
        try:
            text = await self._vision.describe(
                images=[(raw, media_type)], prompt=PERCEPTION_PROMPT
            )
        except Exception as exc:  # noqa: BLE001 - 描述失败不等于抓屏失败
            self.state.failures += 1
            self.state.last_error = f"vision:{type(exc).__name__}"
            logger.warning("perception describe failed: %s", type(exc).__name__)
            return ""
        self.state.described += 1
        return str(text).strip()

    def render(self, now: datetime | None = None) -> str | None:
        """给提示词用的一段话；没有值或没有描述时返回 None。"""

        fresh = [item for item in self.observations(now) if item.description]
        if not fresh:
            return None
        lines = [f"- {item.description}" for item in fresh]
        header = "你刚才在屏幕上看到的（背景参考，不要逐句复述）："
        return header + "\n" + "\n".join(lines)

    def latest_candidate(self, now: datetime | None = None) -> str | None:
        """主动开口的候选：最新一条有描述的观察。"""

        fresh = [item for item in self.observations(now) if item.description]
        return fresh[0].description if fresh else None

    def status(self, now: datetime | None = None) -> dict[str, Any]:
        moment = now or self._clock.now()
        return {
            "available": self.available,
            "interval_s": self._interval_s,
            "observations": len(self.observations(moment)),
            "counters": {
                "captures": self.state.captures,
                "described": self.state.described,
                "duplicates": self.state.duplicates,
                "failures": self.state.failures,
            },
            "last_error": self.state.last_error or None,
        }


def _digest(image_b64: str) -> str:
    """像素哈希：同一帧重复抓到要认出来。"""

    import hashlib

    return hashlib.sha256(image_b64.encode("ascii", "ignore")).hexdigest()[:16]


def _screenshot_action(action_id: str) -> Any:
    from sora.ports.desktop import DesktopAction

    return DesktopAction(action_id=action_id, kind="screenshot", payload={})
