"""A background step must terminate, or the feature that depends on it dies.

The autonomy heartbeat awaits each step directly. A model call that never
returns is therefore not a slow step -- it is the end of autonomy: the tick
never completes, the loop never runs again, and the attempt stays ``dispatched``
with its budget reserved until somebody restarts Core.

The transport timeout was supposed to prevent this and does not. An httpx (or
any transport) timeout is **per operation**, not wall-clock: a provider that
sends one chunk every 29 seconds under a 30-second read timeout never trips it.
So the deadline is enforced here, around the consumption of the stream, where
"deadline" means what a person means by it.

What these tests pin:

- a provider that stalls forever ends the step within the deadline;
- a provider that *drips* chunks slowly is also bounded (the per-operation trap);
- a timed-out step keeps its budget as ``unknown`` -- the request may be billed;
- the reason is ``deadline_exceeded``, not ``provider_failed``, so a step we
  deliberately stopped is distinguishable from one that broke;
- a step that finishes inside the deadline is unaffected.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.activity import ActivityStore
from sora.application.activity_budget import UNKNOWN, ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import ActivityStepService, StepCommand
from sora.application.activity_model_step import (
    ControlledCallPolicy,
    ModelStepExecutor,
)
from sora.ports.clock import FakeClock
from sora.ports.model import ModelAdapterCapabilities, ModelChunk, ModelUsage
from sora.store import apply_migrations, create_engine, dispose_engine


async def citable_source(engine) -> str:
    """一条真实存在的证据行。步边界现在会核它（审计 F-4）。"""

    from sora.cognition.store import CognitionStore

    return await CognitionStore(engine).append_evidence(
        content="测试用的可引用来源", source="test"
    )

NOW = datetime(2026, 10, 4, 13, 0, tzinfo=UTC)
RUNTIME_ID = "runtime-deadline"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "deadline.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


class StallingModel:
    """Yields one chunk, then never finishes.

    The most dangerous shape: the call *started*, so the request may already be
    billed, and it never returns. A drip variant below is worse, because a
    per-operation transport timeout will not catch it either.
    """

    def __init__(self, *, drip: bool = False) -> None:
        self.profile_id = "stalling"
        self.supports_tools = False
        self.capabilities = ModelAdapterCapabilities(
            supports_request_limits=True, reports_usage=True
        )
        self._drip = drip
        self.calls = 0
        self.cancelled = False

    async def stream(self, *, system, history, user_text, tools=None, limits=None):  # type: ignore[no-untyped-def]
        self.calls += 1
        yield ModelChunk(text="她开了个头。", done=False)
        try:
            if self._drip:
                # A chunk per interval, forever. Each gap is under any sane
                # read timeout, so an operation-scoped deadline never fires.
                while True:
                    await asyncio.sleep(0.01)
                    yield ModelChunk(text="还在写。", done=False)
            else:
                await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise


class QuickModel:
    def __init__(self) -> None:
        self.profile_id = "quick"
        self.supports_tools = False
        self.capabilities = ModelAdapterCapabilities(
            supports_request_limits=True, reports_usage=True
        )
        self.last_usage: ModelUsage | None = None
        self.calls = 0

    async def stream(self, *, system, history, user_text, tools=None, limits=None):  # type: ignore[no-untyped-def]
        self.calls += 1
        yield ModelChunk(text="她写完了一段。", done=False)
        usage = ModelUsage(
            request_count=1, input_tokens=60, output_tokens=30, tokens_are_exact=True
        )
        yield ModelChunk(text="", done=True, usage=usage)


def _kit(engine, clock, model, *, deadline_s: float = 0.2):
    activity = ActivityStore(engine)
    budget = ActivityBudgetStore(engine, clock=clock)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id=RUNTIME_ID,
        budget=budget,
        budget_limits=BudgetLimits(request_count=50, input_tokens=90_000, output_tokens=20_000),
    )
    service.register_executor(
        ModelStepExecutor(
            kind="story",
            model=model,
            policy=ControlledCallPolicy(
                deadline_s=deadline_s, require_usage_reporting=False
            ),
        )
    )
    return activity, service, budget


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


@pytest.mark.asyncio
async def test_a_stalled_provider_cannot_wedge_the_step(engine, clock) -> None:
    """The liveness property: the call ends within the deadline, or it ends."""

    model = StallingModel()
    activity, service, _budget = _kit(engine, clock, model, deadline_s=0.2)
    project = await _project(activity)

    snapshot = await asyncio.wait_for(
        service.execute(_command(project, "stall-1")), timeout=5.0
    )
    assert snapshot.phase == "failed"
    assert snapshot.completed_artifact_id is None
    assert model.calls == 1


@pytest.mark.asyncio
async def test_a_dripping_provider_is_also_bounded(engine, clock) -> None:
    """The per-operation trap: frequent chunks defeat a read timeout.

    This is the case an httpx timeout genuinely does not catch, and the reason
    the deadline lives above the adapter.
    """

    model = StallingModel(drip=True)
    activity, service, _budget = _kit(engine, clock, model, deadline_s=0.2)
    project = await _project(activity)

    snapshot = await asyncio.wait_for(
        service.execute(_command(project, "drip-1")), timeout=5.0
    )
    assert snapshot.phase == "failed"
    assert snapshot.completed_artifact_id is None


@pytest.mark.asyncio
async def test_a_timeout_is_reported_as_a_deadline_not_a_broken_provider(
    engine, clock
) -> None:
    """A step we deliberately stopped must not look like one that crashed."""

    model = StallingModel()
    activity, service, _budget = _kit(engine, clock, model, deadline_s=0.2)
    project = await _project(activity)
    snapshot = await asyncio.wait_for(
        service.execute(_command(project, "reason-1")), timeout=5.0
    )
    assert snapshot.phase == "failed"
    assert snapshot.reason_code == "deadline_exceeded"
    assert snapshot.reason_code != "provider_failed"


@pytest.mark.asyncio
async def test_a_timed_out_call_keeps_its_budget_as_unknown(engine, clock) -> None:
    """The request went out. Timing out does not make it free."""

    model = StallingModel()
    activity, service, budget = _kit(engine, clock, model, deadline_s=0.2)
    project = await _project(activity)
    await asyncio.wait_for(service.execute(_command(project, "budget-1")), timeout=5.0)

    held = await budget.snapshot(scope="manual")
    assert held["held"]["request_count"] == 1, "超时不等于免费"
    from sqlalchemy import text

    async with engine.connect() as conn:
        states = {
            str(r[0])
            for r in (
                await conn.execute(
                    text("SELECT DISTINCT accounting_state FROM activity_budget_entries")
                )
            ).all()
        }
    assert UNKNOWN in states, "已派发但结果未知的调用必须按 unknown 记账"


@pytest.mark.asyncio
async def test_the_stalled_stream_is_abandoned_rather_than_left_dangling(
    engine, clock
) -> None:
    """Cancelling the block must actually cancel the awaits inside it."""

    model = StallingModel(drip=True)
    activity, service, _budget = _kit(engine, clock, model, deadline_s=0.2)
    project = await _project(activity)
    await asyncio.wait_for(service.execute(_command(project, "cancel-1")), timeout=5.0)
    assert model.cancelled is True, "流必须被取消，否则协程会泄漏"


@pytest.mark.asyncio
async def test_a_fast_call_is_unaffected_by_the_deadline(engine, clock) -> None:
    """The bound must not cost anything when it is not needed."""

    model = QuickModel()
    activity, service, budget = _kit(engine, clock, model, deadline_s=5.0)
    project = await _project(activity)
    snapshot = await service.execute(_command(project, "quick-1"))
    assert snapshot.phase == "succeeded"
    assert snapshot.completed_artifact_id is not None
    held = await budget.snapshot(scope="manual")
    assert held["held"]["output_tokens"] == 30, "成功时按实报结算"
    assert UNKNOWN not in {
        str(r)
        for r in await _accounting_states(engine)
    }


async def _accounting_states(engine) -> set[str]:
    from sqlalchemy import text

    async with engine.connect() as conn:
        return {
            str(r[0])
            for r in (
                await conn.execute(
                    text("SELECT DISTINCT accounting_state FROM activity_budget_entries")
                )
            ).all()
        }


@pytest.mark.asyncio
async def test_the_heartbeat_survives_a_wedged_step(engine, clock) -> None:
    """The end-to-end liveness claim, stated on the loop that depends on it.

    This is the reason the deadline exists: the autonomy tick awaits the step.
    If a step can hang, autonomy is over -- not degraded, over.
    """

    from sora.application.life_loop import LifeLoop

    ticks: list[str] = []

    async def tick(now: datetime) -> None:
        ticks.append("ran")
        model = StallingModel()
        activity, service, _budget = _kit(engine, clock, model, deadline_s=0.2)
        project = await _project(activity)
        await service.execute(_command(project, f"tick-{len(ticks)}"))

    loop = LifeLoop(clock=clock, interval_s=0.01, on_tick=tick)
    for _ in range(3):
        await asyncio.wait_for(loop.tick_once(), timeout=5.0)
    assert len(ticks) == 3, "每一次 tick 都要能返回，下一次才有机会发生"
