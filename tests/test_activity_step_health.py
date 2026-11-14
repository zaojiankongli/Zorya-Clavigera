# 进度看门（Super-agent 借题，目标闭环架构 v3.2）：步骤管线进健康看板。
#
# HealthBoard 此前只有五个部件；后台步骤的成败没有上报，诊断面分不清
# 「安静的停滞」与「连续失败的步骤」。本切片把 steps 接进看板，并给
# dispatch 环节加上服务层期限（非模型执行器与项目读取没有内层期限，
# 一个挂起的执行器会让 attempt 永远停在 dispatched、预算永远占用）。
#
# 钉住的性质：
# - 执行器连续失败三次 → steps 进入 failing；一次成功清零；
# - 拒绝路径（empty_draft）是设计内的口径选择，不上报；
# - 停滞的执行器被 dispatch 期限终止：deadline_exceeded（不是
#   provider_failed），预算按 unknown 结算（留在 held 里）。

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from sora.application.activity import ActivityStore
from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import ActivityStepService, StepCommand
from sora.health import FAILURES_BEFORE_FAILING, STATE_FAILING, STATE_OK, HealthBoard
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 11, 5, 9, 0, tzinfo=UTC)
RUNTIME_ID = "runtime-step-health"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "step-health.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


@pytest.fixture
def clock():
    return FakeClock(NOW)


class _RecordingBoard:
    """包住真实 HealthBoard，只为数出失败上报的次数。"""

    def __init__(self) -> None:
        self.board = HealthBoard()
        self.failures = 0

    def report_ok(self, part: str) -> None:
        self.board.report_ok(part)

    def report_failure(self, part: str, error: str) -> None:
        self.failures += 1
        self.board.report_failure(part, error)

    def state_of(self, part: str) -> str:
        return self.board.state_of(part)


class _ScriptedExecutor:
    """按脚本行动的执行器替身（与 StallingModel 同一端口边界纪律）。"""

    kind = "story"

    def __init__(self, *, script: list[str]) -> None:
        self.script = list(script)

    async def run(self, *, command: StepCommand, project: dict[str, Any]) -> str:
        action = self.script.pop(0) if self.script else "ok"
        if action == "stall":
            await asyncio.sleep(600)
        if action == "raise":
            raise RuntimeError("executor exploded")
        return "整理后的草稿。"


def _kit(engine, clock, executor, *, dispatch_deadline_s: float = 300.0):
    activity = ActivityStore(engine)
    budget = ActivityBudgetStore(engine, clock=clock)
    health = _RecordingBoard()
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id=RUNTIME_ID,
        budget=budget,
        budget_limits=BudgetLimits(request_count=50, input_tokens=90_000, output_tokens=20_000),
        health=health,
        dispatch_deadline_s=dispatch_deadline_s,
    )
    service.register_executor(executor)
    return activity, service, budget, health


async def _project(activity: ActivityStore) -> dict:
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    await activity.append_contribution(
        project_id=str(project["project_id"]), author="user", content="第一章。"
    )
    refreshed = await activity.get_project(str(project["project_id"]))
    assert refreshed is not None
    return refreshed


def _command(project: dict, key: str) -> StepCommand:
    return StepCommand(
        project_id=str(project["project_id"]),
        activity_kind="story",
        actor="user",
        trigger="manual",
        idempotency_key=key,
        expected_project_revision=int(project["revision"]),
    )


async def test_three_executor_failures_put_steps_into_failing(engine, clock) -> None:
    executor = _ScriptedExecutor(script=["raise", "raise", "raise"])
    activity, service, _budget, health = _kit(engine, clock, executor)
    project = await _project(activity)
    for index in range(FAILURES_BEFORE_FAILING):
        snapshot = await service.execute(_command(project, f"fail-{index}"))
        assert snapshot.phase == "failed"
    assert health.board.state_of("steps") == STATE_FAILING


async def test_one_success_clears_the_failure_count(engine, clock) -> None:
    executor = _ScriptedExecutor(script=["raise", "raise", "ok"])
    activity, service, _budget, health = _kit(engine, clock, executor)
    project = await _project(activity)
    for index in range(2):
        await service.execute(_command(project, f"clear-{index}"))
    assert health.board.state_of("steps") != STATE_OK
    snapshot = await service.execute(_command(project, "clear-ok"))
    assert snapshot.phase == "succeeded"
    assert health.board.state_of("steps") == STATE_OK


async def test_empty_drafts_are_refusals_not_health_failures(engine, clock) -> None:
    """口径：看板只认真故障（崩溃/停滞）。空草稿是付费后模型一侧的
    故障，它的健康归属在 models 部件，本切片不把它算进 steps。"""

    class _EmptyExecutor(_ScriptedExecutor):
        async def run(self, *, command: StepCommand, project: dict[str, Any]) -> str:
            return "   "

    executor = _EmptyExecutor(script=["empty"])
    activity, service, _budget, health = _kit(engine, clock, executor)
    project = await _project(activity)
    snapshot = await service.execute(_command(project, "empty-1"))
    assert snapshot.phase == "failed"
    assert health.board.state_of("steps") == STATE_OK


async def test_a_stalled_executor_is_cut_by_the_dispatch_deadline(
    engine, clock
) -> None:
    """没有内层期限的执行器停滞必须被服务层期限终止，且要被看见。"""

    executor = _ScriptedExecutor(script=["stall"])
    activity, service, budget, health = _kit(
        engine, clock, executor, dispatch_deadline_s=0.2
    )
    project = await _project(activity)
    snapshot = await asyncio.wait_for(
        service.execute(_command(project, "stall-1")), timeout=5.0
    )
    assert snapshot.phase == "failed"
    assert snapshot.reason_code == "deadline_exceeded"
    # 请求可能已经计费：预算按 unknown 结算——结算面留在 held 里就是
    # unknown 的可见形状（settle 会把它清掉，mark_unknown 不会）。
    held = await budget.snapshot(scope="manual")
    assert held["held"]["request_count"] == 1
    assert health.failures >= 1
