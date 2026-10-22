"""她得知道现在几点（审计 G-10）。

Design source: docs/persona/system-prompt.md 的「组装顺序」第 5 段
「时间上下文 | 时钟 + 距上次见面 | 每轮」，以及模板里的
「现在是：{{local_time}}，{{weekday}}」。引擎此前**两样都没有**——
她分不清 23:40 和 09:00，而**主动消息语料反而知道钟点**（boot.morning /
work.late）。一个从来不知道现在几点的人，不住在你同一天里。

本文件钉住：

- **当地钟点与星期几进提示词**（机器本地时区，不是 UTC）；
- **它是一条事实，不是量表**：写着「不要把时间念出来」；
- **不声称身体/诊状态**（困、睡、累这些词是人格围栏的）；
- **注册表里有这一项、排在事实之下、可选可丢**；
- **真回合的 system prompt 里真的有那一行**。

Nothing here runs a Provider.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.ports.clock import FakeClock
from sora.ports.model import ModelChunk
from sora.presence.clock_vocab import WEEKDAY_LABELS, time_context_line, weekday_label
from sora.runtime.contributors import time_context
from sora.runtime.prompt import (
    DEFAULT_PROMPT_ASSEMBLY_REGISTRY,
    MEMORY_FACT_PRIORITY,
)
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


def local_at(day: int, hour: int, minute: int = 0) -> datetime:
    """The UTC instant whose LOCAL clock reads 2026-10-<day> hour:minute."""

    return datetime(2026, 10, day, hour, minute).astimezone(UTC)


def test_the_line_is_the_local_clock_and_weekday() -> None:
    """**当地钟点 + 星期几**，不是 UTC、不是时间戳格式。"""

    moment = local_at(22, 23, 40).astimezone()
    line = time_context_line(moment)
    assert "23:40" in line
    assert "周四" in line
    assert "现在是：" in line
    # Midnight and single-digit minutes render zero-padded.
    midnight = local_at(25, 0, 5).astimezone()
    assert "00:05" in time_context_line(midnight)
    assert "周日" in time_context_line(midnight)
    assert weekday_label(midnight) == WEEKDAY_LABELS[6]


def test_the_line_is_a_fact_and_makes_no_bodily_claim() -> None:
    """**一条事实**：不念时间戳；**不声称身体状态**（围栏的词一个都不许有）。"""

    line = time_context_line(local_at(22, 23, 40).astimezone())
    assert "不要把时间念出来" in line
    assert "语气" in line
    for fenced in ("困", "睡", "累", "饿", "身体", "生病"):
        assert fenced not in line, f"the clock line claims a bodily state: {fenced}"


def test_the_registry_carries_the_time_line_below_the_facts() -> None:
    """**注册表里有这一项**，排在用户事实之下，可选可丢。"""

    spec = next(
        (
            item
            for item in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs
            if item.id == "time.context"
        ),
        None,
    )
    assert spec is not None, "the clock contributor is not registered"
    assert spec.required is False
    assert spec.priority == 43
    assert spec.priority < MEMORY_FACT_PRIORITY
    assert spec.section == "time"
    assert spec.stability == "volatile"


async def test_the_contributor_reads_the_injected_clock() -> None:
    """**注入的钟**：同一条事实；没有钟就安静（不编一个时间）。"""

    clock = FakeClock(local_at(22, 23, 40))
    line = await time_context(clock, "")
    assert line is not None and "23:40" in line and "周四" in line
    assert await time_context(None, "") is None


class _CapturingModel:
    profile_id = "configured-test-model"
    supports_tools = False

    def __init__(self) -> None:
        self.systems: list[str] = []

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        self.systems.append(str(kwargs["system"]))
        yield ModelChunk(text="收到。", done=True)


@pytest_asyncio.fixture
async def runtime_rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "clock.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    model = _CapturingModel()
    clock = FakeClock(local_at(22, 23, 40))

    async def emit(kind: str, payload: dict) -> None:
        return None

    runs = RunController(store, model, emit, clock=clock)
    yield runs, model
    await dispose_engine(engine)


async def test_a_real_turn_has_the_time_in_her_prompt(runtime_rig) -> None:
    """**真回合**：捕获的 system prompt 里有那一行。"""

    runs, model = runtime_rig
    started = await runs.send(conversation_id=None, text="还没睡？")
    active = runs._active.get(started["run_id"])
    if active is not None:
        await asyncio.wait_for(active.task, timeout=10)
    system = model.systems[-1] if model.systems else ""
    assert "现在是：" in system, "the clock line never reached the prompt"
    assert "23:40" in system
    assert "周四" in system
