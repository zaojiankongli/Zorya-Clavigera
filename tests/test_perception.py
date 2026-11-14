# G1：画面感知循环。
#
# 三条边界在这里被钉住：观察有界且不重复记、没有视觉时不编内容、提示词那一项
# 只在真的看见过才出现。抓屏走的是真实的桌面动作门，用假执行器驱动。

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from sora.application.perception import (
    MAX_AGE,
    MAX_OBSERVATIONS,
    PerceptionLoop,
    perception_enabled,
)
from sora.capability.desktop_actions import DesktopActionGate
from sora.ports.desktop import DesktopResult


class FixedClock:
    def __init__(self, moment: datetime) -> None:
        self.moment = moment

    def now(self) -> datetime:
        return self.moment

    def advance(self, **kwargs: Any) -> None:
        self.moment = self.moment + timedelta(**kwargs)


def _png_b64(payload: bytes) -> str:
    return base64.b64encode(payload).decode("ascii")


class _ScreenPort:
    """会「抓屏」的执行器：按脚本返回内容，用来换出不同的帧。"""

    def __init__(self, frames: list[bytes] | None = None) -> None:
        self.frames = list(frames or [b"frame-one"])
        self.calls: list[str] = []

    @property
    def available(self) -> bool:
        return True

    async def apply(self, action):  # noqa: ANN001
        self.calls.append(action.action_id)
        payload = self.frames[0] if len(self.frames) == 1 else self.frames.pop(0)
        return DesktopResult(
            ok=True,
            detail="applied",
            data={
                "media_type": "image/png",
                "width": 1920,
                "height": 1080,
                "image_base64": _png_b64(payload),
            },
        )


class _DownPort:
    @property
    def available(self) -> bool:
        return False

    async def apply(self, action):  # noqa: ANN001
        raise AssertionError("没有执行器时不该被调用")


class _Vision:
    """按顺序回话的视觉替身：每次调用取下一句，用完之后重复最后一句。"""

    def __init__(self, *texts: str) -> None:
        self.prompts: list[str] = []
        self.images: list[list[tuple[bytes, str]]] = []
        self._texts = list(texts) or ["记事本开着，光标在最后一行。"]
        self._used = 0

    async def describe(self, *, images, prompt):  # noqa: ANN001
        self.images.append(list(images))
        self.prompts.append(prompt)
        index = min(self._used, len(self._texts) - 1)
        self._used += 1
        return self._texts[index]


class _BrokenVision:
    async def describe(self, *, images, prompt):  # noqa: ANN001
        raise RuntimeError("vision_down")


def _loop(
    port: Any, *, vision: Any | None = None, clock: FixedClock | None = None
) -> PerceptionLoop:
    gate = DesktopActionGate(port, clock=clock) if clock else DesktopActionGate(port)
    return PerceptionLoop(gate, vision=vision, clock=clock)


def fixed() -> FixedClock:
    return FixedClock(datetime(2026, 11, 12, 12, 0, tzinfo=UTC))


# --- 开关 ---


def test_perception_is_off_unless_declared() -> None:
    assert perception_enabled({}) is False
    assert perception_enabled({"SORA_PERCEPTION": ""}) is False
    assert perception_enabled({"SORA_PERCEPTION": "no"}) is False
    assert perception_enabled({"SORA_PERCEPTION": "1"}) is True
    assert perception_enabled({"SORA_PERCEPTION": "ON"}) is True


def test_a_non_positive_interval_is_refused() -> None:
    with pytest.raises(ValueError, match="interval_s must be positive"):
        PerceptionLoop(DesktopActionGate(_ScreenPort()), interval_s=0)


# --- 抓取 ---


async def test_a_capture_is_recorded_with_its_size() -> None:
    clock = fixed()
    loop = _loop(_ScreenPort(), clock=clock)
    observation = await loop.capture_once()
    assert observation is not None
    assert observation.width == 1920
    assert observation.height == 1080
    assert observation.description == "", "没有视觉时不编内容"
    assert loop.state.captures == 1
    assert loop.state.described == 0


async def test_the_capture_uses_the_approved_action_path() -> None:
    port = _ScreenPort()
    clock = fixed()
    loop = _loop(port, clock=clock)
    await loop.capture_once()
    # 走的是门的 action_id 前缀，与模型发起的动作在审计里分得开。
    assert port.calls[0].startswith("perception-")


async def test_no_executor_records_the_reason_and_captures_nothing() -> None:
    loop = _loop(_DownPort(), clock=fixed())
    assert loop.available is False
    assert await loop.capture_once() is None
    assert loop.state.last_error == "no_desktop_executor"
    assert loop.state.captures == 0


async def test_the_same_frame_is_not_recorded_twice() -> None:
    clock = fixed()
    loop = _loop(_ScreenPort(), clock=clock)
    assert await loop.capture_once() is not None
    assert await loop.capture_once() is None
    assert loop.state.duplicates == 1
    assert len(loop.observations()) == 1


async def test_a_changed_frame_is_recorded() -> None:
    clock = fixed()
    loop = _loop(_ScreenPort([b"frame-one", b"frame-two"]), clock=clock)
    assert await loop.capture_once() is not None
    clock.advance(seconds=2)
    second = await loop.capture_once()
    assert second is not None
    assert len(loop.observations()) == 2


async def test_the_window_is_bounded() -> None:
    clock = fixed()
    frames = [f"frame-{index}".encode() for index in range(MAX_OBSERVATIONS + 3)]
    loop = _loop(_ScreenPort(frames), clock=clock)
    for _ in range(MAX_OBSERVATIONS + 3):
        await loop.capture_once()
        clock.advance(seconds=1)
    assert len(loop.observations()) == MAX_OBSERVATIONS


async def test_a_stale_observation_stops_counting() -> None:
    clock = fixed()
    loop = _loop(_ScreenPort([b"a", b"b"]), clock=clock, vision=_Vision())
    await loop.capture_once()
    assert loop.observations()
    clock.advance(minutes=MAX_AGE.total_seconds() / 60 + 1)
    assert loop.observations() == []


# --- 描述 ---


async def test_a_configured_vision_describes_the_frame() -> None:
    vision = _Vision()
    clock = fixed()
    loop = _loop(_ScreenPort(), clock=clock, vision=vision)
    observation = await loop.capture_once()
    assert observation is not None
    assert observation.description == "记事本开着，光标在最后一行。"
    assert loop.state.described == 1
    # 问的是「现在在发生什么」，不是「这张图里有什么」。
    assert "现在正在发生什么" in vision.prompts[0]


async def test_a_broken_vision_keeps_the_capture_and_says_why() -> None:
    clock = fixed()
    loop = _loop(_ScreenPort(), clock=clock, vision=_BrokenVision())
    observation = await loop.capture_once()
    assert observation is not None, "描述失败不该丢掉这一帧"
    assert observation.description == ""
    assert loop.state.failures == 1
    assert loop.state.last_error.startswith("vision:")


# --- 读取面 ---


async def test_render_lists_the_recent_descriptions() -> None:
    clock = fixed()
    loop = _loop(_ScreenPort([b"x", b"y"]), clock=clock, vision=_Vision())
    await loop.capture_once()
    clock.advance(seconds=2)
    await loop.capture_once()
    text = loop.render()
    assert text is not None
    assert "背景参考" in text
    assert text.count("- ") == 2


async def test_render_is_quiet_without_a_description() -> None:
    clock = fixed()
    loop = _loop(_ScreenPort(), clock=clock)
    await loop.capture_once()
    assert loop.render() is None, "没有描述时不占提示词预算"
    assert loop.latest_candidate() is None


async def test_the_latest_description_is_the_candidate() -> None:
    clock = fixed()
    loop = _loop(_ScreenPort([b"x", b"y"]), clock=clock, vision=_Vision("第一条", "第二条"))
    await loop.capture_once()
    clock.advance(seconds=2)
    await loop.capture_once()
    assert loop.latest_candidate() == "第二条", "候选是最新一条，不是第一条"


async def test_status_reports_availability_and_counters() -> None:
    clock = fixed()
    loop = _loop(_ScreenPort(), clock=clock)
    await loop.capture_once()
    status = loop.status()
    assert status["available"] is True
    assert status["observations"] == 1
    assert status["counters"]["captures"] == 1
    assert status["last_error"] is None
