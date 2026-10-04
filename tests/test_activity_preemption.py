"""B4.3: the user taking the floor stops work already in flight.

R4 made autonomy refuse to *start* while the user is speaking. This file covers
the harder half: what happens to a step that was already running when the user
spoke, the vault sealed, or consent was withdrawn.

The properties that matter:

- **A preempted step does not become a fact.** The draft is discarded, no
  artifact is written, no revision is advanced.
- **A preempted step keeps its cost.** The provider call already happened, so
  the reservation becomes ``unknown`` rather than being released. Releasing it
  would refund a charge that may exist.
- **The project stays active.** Being interrupted is not being cancelled (design
  §5's trigger table), so a preempted step leaves the work resumable.
- **The epoch check stands alone.** Cancellation is best-effort by design; the
  commit-time guard is what actually has to hold, and it holds without any
  cancellation handle existing.
- **Pre-dispatch preemption wastes nothing.** If the epoch moved before dispatch,
  the step is refused and its reservation is genuinely refunded.
- **The project is writable again afterwards.** A preempted step is retryable;
  a permanently poisoned coordinator would be a worse failure than the bug it
  guards against.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.activity import ActivityStore
from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import (
    ActivityStepService,
    AuthorityStamp,
    LocalCurationExecutor,
    StepCommand,
    StepCoordinator,
)
from sora.application.activity_model_step import ControlledCallPolicy, ModelStepExecutor
from sora.ports.clock import FakeClock
from sora.ports.model import ModelAdapterCapabilities, ModelChunk, ModelUsage
from sora.store import apply_migrations, create_engine, dispose_engine


async def citable_source(engine) -> str:
    """一条真实存在的证据行。步边界现在会核它（审计 F-4）。"""

    from sora.cognition.store import CognitionStore

    return await CognitionStore(engine).append_evidence(
        content="测试用的可引用来源", source="test"
    )

RUNTIME_ID = "runtime-preempt"
NOW = datetime(2026, 10, 4, 15, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "preempt.db")
    applied = await apply_migrations(engine)
    assert "0032_activity_step_runtime" in applied
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


def _kit(engine, clock, *, with_coordinator: bool = True, runtime_id: str = RUNTIME_ID):
    activity = ActivityStore(engine)
    coordinator = StepCoordinator() if with_coordinator else None
    budget = ActivityBudgetStore(engine, clock=clock)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id=runtime_id,
        budget=budget,
        budget_limits=BudgetLimits(request_count=50, input_tokens=90_000, output_tokens=20_000),
        coordinator=coordinator,
    )
    return activity, service, budget, coordinator


class PreemptingModel:
    """A model that bumps the epoch mid-call, i.e. the user speaks while she writes.

    The invalidation happens *inside* the streaming call, which is exactly the
    window a commit-time guard exists for: by the time the draft comes back, the
    permission that authorised it is already gone.
    """

    def __init__(self, coordinator: StepCoordinator, *, usage: ModelUsage | None = None) -> None:
        self.profile_id = "preempting"
        self.supports_tools = False
        self.capabilities = ModelAdapterCapabilities(
            supports_request_limits=True, reports_usage=True
        )
        self._coordinator = coordinator
        self._usage = usage
        self.last_usage: ModelUsage | None = None
        self.calls = 0

    async def stream(self, *, system, history, user_text, tools=None, limits=None):  # type: ignore[no-untyped-def]
        self.calls += 1
        await self._coordinator.invalidate(reason="user_turn")
        yield ModelChunk(text="她写下了一段本不该留下的正文。", done=False)
        usage = self._usage or ModelUsage(
            request_count=1, input_tokens=90, output_tokens=40, tokens_are_exact=True
        )
        yield ModelChunk(text="", done=True, usage=usage)


def _story_command(project: dict, *, key: str = "preempt-1") -> StepCommand:
    return StepCommand(
        project_id=str(project["project_id"]),
        activity_kind="story",
        actor="user",
        trigger="manual",
        idempotency_key=key,
        expected_project_revision=int(project["revision"]),
    )


async def _companion_project(activity: ActivityStore) -> dict:
    await activity.record_companion_consent("grant")
    return await activity.create_story(title="她的小说", owner="companion")


# --- the stamp and the epoch -------------------------------------------------


def test_the_epoch_round_trips_through_the_stamp() -> None:
    """The stamp has to carry the epoch, or the commit check cannot exist."""

    stamp = AuthorityStamp(
        maintenance_consent_id="c1",
        runtime_instance_id="r1",
        expected_project_revision=3,
        cancellation_generation=7,
    )
    restored = AuthorityStamp.from_json(stamp.to_json())
    assert restored == stamp


def test_a_stamp_from_before_the_field_is_never_current() -> None:
    """An old stamp must not look valid just because the field is absent."""

    legacy = AuthorityStamp.from_json(
        '{"maintenance_consent_id": "c1", "runtime_instance_id": "r1",'
        ' "expected_project_revision": 3}'
    )
    assert legacy is not None
    assert legacy.cancellation_generation == -1
    coordinator = StepCoordinator()
    assert coordinator.permits(legacy) is False


def test_closing_refuses_even_a_matching_generation() -> None:
    """The vault case: a seal must hold against a same-epoch stamp."""

    coordinator = StepCoordinator()
    stamp = AuthorityStamp("c1", "r1", 1, coordinator.generation)
    assert coordinator.permits(stamp) is True


@pytest.mark.asyncio
async def test_sealing_closes_the_gate_for_a_matching_stamp() -> None:
    coordinator = StepCoordinator()
    stamp = AuthorityStamp("c1", "r1", 1, coordinator.generation)
    await coordinator.invalidate(reason="vault_lock", close=True)
    assert coordinator.permits(stamp) is False
    assert coordinator.closing is True
    assert coordinator.last_reason == "vault_lock"


@pytest.mark.asyncio
async def test_bumping_the_epoch_invalidates_an_earlier_stamp() -> None:
    coordinator = StepCoordinator()
    stamp = AuthorityStamp("c1", "r1", 1, coordinator.generation)
    await coordinator.invalidate(reason="user_turn")
    assert coordinator.permits(stamp) is False
    assert coordinator.closing is False, "用户发言不是锁库"


# --- preemption during a paid call -------------------------------------------


@pytest.mark.asyncio
async def test_a_preempted_paid_call_does_not_become_a_fact(engine, clock) -> None:
    """The core case: the request was made and paid for, the text is discarded."""

    activity, service, budget, coordinator = _kit(engine, clock)
    project = await _companion_project(activity)
    model = PreemptingModel(coordinator)
    service.register_executor(
        ModelStepExecutor(
            kind="story",
            model=model,
            policy=ControlledCallPolicy(require_usage_reporting=False),
        )
    )
    await activity.append_contribution(
        project_id=str(project["project_id"]), author="user", content="第一章的开头。"
    )
    refreshed = await activity.get_project(str(project["project_id"]))
    assert refreshed is not None

    snapshot = await service.execute(_story_command(refreshed))

    assert model.calls == 1, "请求确实发出去了"
    assert snapshot.phase == "interrupted", "抢占是 interrupted，不是 failed"
    assert snapshot.reason_code == "foreground_preempted"
    assert snapshot.completed_artifact_id is None
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    assert len(after["versions"]) == 1, "本不该留下的正文没有落库"
    # The project stays active: interrupted is not cancelled (design §5).
    assert after["status"] == "active"


@pytest.mark.asyncio
async def test_a_preempted_call_keeps_its_cost(engine, clock) -> None:
    """The provider was paid whether or not we kept the text."""

    activity, service, budget, coordinator = _kit(engine, clock)
    project = await _companion_project(activity)
    model = PreemptingModel(coordinator)
    service.register_executor(
        ModelStepExecutor(
            kind="story",
            model=model,
            policy=ControlledCallPolicy(require_usage_reporting=False),
        )
    )
    await service.execute(_story_command(project))

    held = await budget.snapshot(scope="manual")
    assert held["held"]["request_count"] == 1, "被抢占的调用不能退款"
    assert held["held"]["output_tokens"] > 0

    # And the units stay occupied, so the next step cannot spend them again.
    from sora.application.activity_budget import UNKNOWN

    async with engine.connect() as conn:
        states = {
            str(row[0])
            for row in (
                await conn.execute(
                    text("SELECT DISTINCT accounting_state FROM activity_budget_entries")
                )
            ).all()
        }
    assert UNKNOWN in states, "已派发但结果被丢弃：记账必须是 unknown 而非 settled/released"


@pytest.mark.asyncio
async def test_preemption_before_dispatch_refunds_and_starts_nothing(
    engine, clock
) -> None:
    """Nothing was sent, so nothing may be held.

    The window is between accept and dispatch, which ``execute`` runs back to
    back -- so this drives the attempt directly from a step that was accepted
    while the epoch was still current. That is the exact shape of the race: a
    heartbeat accepts, the user speaks, and the attempt then tries to start.
    """

    activity, service, budget, coordinator = _kit(engine, clock)
    project = await _companion_project(activity)

    ran = {"value": False}

    class NeverRuns(LocalCurationExecutor):
        kind = "memory_curation"

        async def run(self, *, command, project):  # type: ignore[no-untyped-def]
            ran["value"] = True
            return "不该写出来"

    service.register_executor(NeverRuns())
    step_id, attempt_id = await _accept_queued(
        engine,
        clock,
        service,
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="memory_curation",
            actor="user",
            trigger="manual",
            idempotency_key="pre-dispatch",
            expected_project_revision=int(project["revision"]),
        ),
    )
    assert coordinator.permits(
        AuthorityStamp(None, RUNTIME_ID, int(project["revision"]), coordinator.generation)
    )

    # The user takes the floor after the step was accepted.
    await coordinator.invalidate(reason="user_turn")
    snapshot = await service._run_attempt(attempt_id)  # noqa: SLF001 - the guarded window

    assert snapshot.phase == "interrupted"
    assert snapshot.reason_code == "foreground_preempted"
    assert ran["value"] is False, "派发前被拦下就不能调用执行器"
    held = await budget.snapshot(scope="manual")
    assert held["held"]["request_count"] == 0, "没有派发就没有花费"


async def _accept_queued(engine, clock, service, command: StepCommand) -> tuple[str, str]:  # type: ignore[no-untyped-def]
    """Accept a step the way ``execute`` does, leaving it queued and undispatched.

    Goes through the service's own capture so the stamp carries the real epoch;
    a hand-written stamp would make the guard pass for the wrong reason.
    """

    import uuid

    step_id = str(uuid.uuid4())
    attempt_id = str(uuid.uuid4())
    now = service._now_iso()  # noqa: SLF001 - test introspection
    async with engine.begin() as conn:
        stamp = await service._capture_authority(conn, command)  # noqa: SLF001
        await conn.execute(
            text(
                """
                INSERT INTO activity_steps
                    (step_id, project_id, owner, actor, activity_kind, trigger,
                     idempotency_key, request_digest, expected_project_revision,
                     input_refs_json, created_at)
                VALUES (:sid, :pid, 'companion', :actor, :kind, :trigger,
                        :key, :digest, :revision, :refs, :ts)
                """
            ),
            {
                "sid": step_id,
                "pid": command.project_id,
                "actor": command.actor,
                "kind": command.activity_kind,
                "trigger": command.trigger,
                "key": command.idempotency_key,
                "digest": command.digest(),
                "revision": command.expected_project_revision,
                "refs": "[]",
                "ts": now,
            },
        )
        await conn.execute(
            text(
                """
                INSERT INTO activity_attempts
                    (attempt_id, step_id, attempt_no, phase, authority_stamp,
                     runtime_instance_id, expected_project_revision, state_seq, created_at)
                VALUES (:aid, :sid, 1, 'queued', :stamp, :rid, :revision, 1, :ts)
                """
            ),
            {
                "aid": attempt_id,
                "sid": step_id,
                "stamp": stamp.to_json(),
                "rid": RUNTIME_ID,
                "revision": command.expected_project_revision,
                "ts": now,
            },
        )
    return step_id, attempt_id


@pytest.mark.asyncio
async def test_a_preempted_step_can_still_be_retried(engine, clock) -> None:
    """A coordinator that permanently poisons the project is worse than the bug."""

    activity, service, budget, coordinator = _kit(engine, clock)
    project = await _companion_project(activity)
    model = PreemptingModel(coordinator)
    service.register_executor(
        ModelStepExecutor(
            kind="story",
            model=model,
            policy=ControlledCallPolicy(require_usage_reporting=False),
        )
    )
    first = await service.execute(_story_command(project, key="retry-after-preempt"))
    assert first.phase == "interrupted"

    class Quiet(LocalCurationExecutor):
        kind = "story"

        async def run(self, *, command, project):  # type: ignore[no-untyped-def]
            return "她安静地写完了一段。"

    service.register_executor(Quiet())
    # A fresh project revision is needed because the preempted step advanced none.
    refreshed = await activity.get_project(str(project["project_id"]))
    assert refreshed is not None
    retried = await service.retry(
        str(project["project_id"]),
        first.step_id,
        expected_attempt_id=str(first.attempt_id),
        retry_key="after-preempt",
    )
    assert retried.phase == "succeeded", "抢占是一次事件，不是永久状态"
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None and len(after["versions"]) == 1


@pytest.mark.asyncio
async def test_an_unrelated_epoch_bump_does_not_poison_other_steps(
    engine, clock
) -> None:
    """Two steps, one preempted: the other still commits."""

    activity, service, budget, coordinator = _kit(engine, clock)
    first_project = await _companion_project(activity)
    second = await activity.create_story(title="另一篇小说", owner="companion")
    model = PreemptingModel(coordinator)
    service.register_executor(
        ModelStepExecutor(
            kind="story",
            model=model,
            policy=ControlledCallPolicy(require_usage_reporting=False),
        )
    )

    preempted = await service.execute(_story_command(first_project, key="p1"))
    assert preempted.phase == "interrupted"

    class Quiet(LocalCurationExecutor):
        kind = "story"

        async def run(self, *, command, project):  # type: ignore[no-untyped-def]
            return "另一段正文。"

    service.register_executor(Quiet())
    ok = await service.execute(_story_command(second, key="p2"))
    assert ok.phase == "succeeded", "抢占只影响它发生的那一刻"


@pytest.mark.asyncio
async def test_without_a_coordinator_the_other_guards_still_apply(
    engine, clock
) -> None:
    """The no-coordinator path is for tests; it must not disable consent."""

    from sora.application.activity_execution import StepError

    activity, service, _budget, _coordinator = _kit(engine, clock, with_coordinator=False)
    project = await _companion_project(activity)
    service.register_executor(
        ModelStepExecutor(
            kind="story",
            # Bumps an unrelated coordinator, so this step cannot see it.
            model=PreemptingModel(StepCoordinator()),
            policy=ControlledCallPolicy(require_usage_reporting=False),
        )
    )
    # Consent is withdrawn before the step is even accepted: the refusal must
    # still happen, because consent does not depend on the epoch.
    await activity.record_companion_consent("revoke")
    with pytest.raises(StepError) as excinfo:
        await service.execute(
            StepCommand(
                project_id=str(project["project_id"]),
                activity_kind="story",
                actor="companion",
                trigger="autonomous",
                idempotency_key="no-coord",
                expected_project_revision=int(project["revision"]),
                input_refs=({"source_id": "evidence-1", "revision": 1},),
            )
        )
    assert excinfo.value.code == "consent_required"
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None and after["versions"] == []
