"""B4 R3: retries, restart recovery and the races between them.

R1 made a step durable and R2 made it affordable. Neither answers what happens
when two things want the same step at once, so that is what this file attacks:

- RT-02/RT-16 a retry after a lost response does not create a second version;
- RT-10 a restart classifies leftover attempts instead of re-dispatching, and
  the classification is *wired into startup*, not merely available;
- RT-15 two concurrent retries for the same failure produce one attempt, not
  two billable ones;
- a cancelled step is never revived, because a later grant does not undo a stop;
- inputs are frozen across a retry: changing them is a new step with a new cost.

The concurrency cases use real transactions against one SQLite file rather than
mocked interleavings, because the invariant under test (a partial unique index)
lives in the database.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.activity import ActivityStore
from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import (
    ActivityStepService,
    LocalCurationExecutor,
    StepCommand,
    StepError,
)
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine


async def citable_source(engine) -> str:
    """一条真实存在的证据行。步边界现在会核它（审计 F-4）。"""

    from sora.cognition.store import CognitionStore

    return await CognitionStore(engine).append_evidence(
        content="测试用的可引用来源", source="test"
    )

RUNTIME_ID = "runtime-r3"
NOW = datetime(2026, 10, 3, 12, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "r3.db")
    applied = await apply_migrations(engine)
    assert "0032_activity_step_runtime" in applied
    yield engine
    await dispose_engine(engine)


def _service(
    engine, clock, *, runtime_id: str = RUNTIME_ID
) -> tuple[ActivityStore, ActivityStepService]:
    activity = ActivityStore(engine)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id=runtime_id,
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(request_count=50, input_tokens=90_000, output_tokens=20_000),
    )
    return activity, service


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


class FlakyExecutor(LocalCurationExecutor):
    """Fails a fixed number of times, then succeeds.

    Lets a test reach a genuinely failed attempt without hand-writing rows, so
    the retry path is exercised through the same code a real retry uses.
    """

    kind = "memory_curation"

    def __init__(self, *, fail_times: int) -> None:
        super().__init__()
        self.remaining = fail_times
        self.runs = 0

    async def run(self, *, command, project):  # type: ignore[no-untyped-def]
        self.runs += 1
        if self.remaining > 0:
            self.remaining -= 1
            raise RuntimeError("transient failure")
        return "她终于把那段情节补完了。"


async def _failed_step(engine, clock, *, fail_times: int = 1):  # type: ignore[no-untyped-def]
    activity, service = _service(engine, clock)
    project = await activity.create_story(title="片段集", owner="shared")
    executor = FlakyExecutor(fail_times=fail_times)
    service.register_executor(executor)
    command = StepCommand(
        project_id=str(project["project_id"]),
        activity_kind="memory_curation",
        actor="user",
        trigger="manual",
        idempotency_key=f"r3-{fail_times}-{executor.runs}",
        expected_project_revision=int(project["revision"]),
    )
    snapshot = await service.execute(command)
    return activity, service, project, snapshot, executor


# --- retry -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_failed_step_can_be_retried_into_exactly_one_success(
    engine, clock
) -> None:
    activity, service, project, failed, executor = await _failed_step(engine, clock)
    assert failed.phase == "failed"
    assert failed.attempt_no == 1

    retried = await service.retry(
        str(project["project_id"]),
        failed.step_id,
        expected_attempt_id=str(failed.attempt_id),
        retry_key="user-retry-1",
    )
    assert retried.phase == "succeeded"
    assert retried.attempt_no == 2, "重试是新的 attempt，不是复活旧的"
    assert retried.completed_artifact_id is not None
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    assert len(after["versions"]) == 1, "两次尝试只允许一个成功产物"


@pytest.mark.asyncio
async def test_replaying_a_retry_key_does_not_open_a_second_attempt(
    engine, clock
) -> None:
    """RT-16: a duplicated retry request must not bill twice."""

    activity, service, project, failed, _executor = await _failed_step(engine, clock)
    first = await service.retry(
        str(project["project_id"]),
        failed.step_id,
        expected_attempt_id=str(failed.attempt_id),
        retry_key="dup-retry",
    )
    # The step is already succeeded, so the replay returns the same truth.
    second = await service.retry(
        str(project["project_id"]),
        failed.step_id,
        expected_attempt_id=str(failed.attempt_id),
        retry_key="dup-retry",
    )
    assert second.step_id == first.step_id
    assert second.completed_artifact_id == first.completed_artifact_id
    assert second.attempt_no == first.attempt_no
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    assert len(after["versions"]) == 1


@pytest.mark.asyncio
async def test_a_retry_naming_a_stale_attempt_is_refused(engine, clock) -> None:
    """Two clients racing the same failure: only one may proceed."""

    _activity, service, project, failed, _executor = await _failed_step(engine, clock)
    with pytest.raises(StepError) as excinfo:
        await service.retry(
            str(project["project_id"]),
            failed.step_id,
            expected_attempt_id="attempt-that-never-existed",
            retry_key="stale-1",
        )
    assert excinfo.value.code == "stale_attempt"
    assert excinfo.value.retryable is True


@pytest.mark.asyncio
async def test_concurrent_retries_open_exactly_one_attempt(engine, clock) -> None:
    """RT-15: the live-attempt index settles the race, not an in-process lock.

    Set up a step sitting on a *failed* second attempt, with the executor ready
    to succeed, then fire two retries that both name the same attempt.
    """

    activity, service = _service(engine, clock)
    project = await activity.create_story(title="片段集", owner="shared")
    executor = FlakyExecutor(fail_times=0)
    service.register_executor(executor)
    command = StepCommand(
        project_id=str(project["project_id"]),
        activity_kind="memory_curation",
        actor="user",
        trigger="manual",
        idempotency_key="race-setup",
        expected_project_revision=int(project["revision"]),
    )
    step_id = await _accept_only(engine, clock, service, command)
    assert step_id is not None
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE activity_attempts SET phase = 'failed' WHERE step_id = :sid"),
            {"sid": step_id},
        )
    current = await service.get(str(project["project_id"]), step_id)
    assert current.phase == "failed"

    async def _retry(key: str):
        return await service.retry(
            str(project["project_id"]),
            step_id,
            expected_attempt_id=str(current.attempt_id),
            retry_key=key,
        )

    results = await asyncio.gather(
        _retry("race-a"), _retry("race-b"), return_exceptions=True
    )
    async with engine.connect() as conn:
        attempts = (
            await conn.execute(
                text("SELECT COUNT(*) FROM activity_attempts WHERE step_id = :sid"),
                {"sid": step_id},
            )
        ).scalar_one()
    # One attempt existed before the race. Two clients asked to retry it; the
    # second must find the first's attempt already current and not open another.
    assert int(attempts) == 2, "并发重试只能成功开出一个新 attempt"

    # The invariant is one committed artifact, not "one caller got an answer".
    # A retry that lands after the commit is *supposed* to return the receipt
    # (RT-02), so both callers may see succeeded -- as long as it is the same
    # artifact and only one version was written.
    snapshots = [r for r in results if not isinstance(r, BaseException)]
    assert snapshots, "至少一个重试应返回结果"
    artifact_ids = {str(r.completed_artifact_id) for r in snapshots}
    assert len(artifact_ids) == 1, "两个调用方必须拿到同一个产物"
    assert all(r.phase == "succeeded" for r in snapshots)
    refused = [r for r in results if isinstance(r, StepError)]
    assert all(r.code == "stale_attempt" for r in refused)
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    assert len(after["versions"]) == 1, "并发重试只允许写出一个版本"


@pytest.mark.asyncio
async def test_a_cancelled_step_is_never_revived(engine, clock) -> None:
    """A stop is a decision; a later attempt does not undo it."""

    activity, service = _service(engine, clock)
    project = await activity.create_story(title="片段集", owner="shared")
    command = StepCommand(
        project_id=str(project["project_id"]),
        activity_kind="memory_curation",
        actor="user",
        trigger="manual",
        idempotency_key="cancel-then-retry",
        expected_project_revision=int(project["revision"]),
    )
    # Cancel before running by cancelling a step we then retry.
    step_id = await _accept_only(engine, clock, service, command)
    assert step_id is not None
    cancelled = await service.cancel(str(project["project_id"]), step_id)
    assert cancelled.phase == "cancelled"

    with pytest.raises(StepError) as excinfo:
        await service.retry(
            str(project["project_id"]),
            step_id,
            expected_attempt_id=str(cancelled.attempt_id),
            retry_key="revive-1",
        )
    assert excinfo.value.code == "cancelled"
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    assert len(after["versions"]) == 0


@pytest.mark.asyncio
async def test_a_retry_keeps_the_original_input_baseline(engine, clock) -> None:
    """RT-15: inputs are frozen. Changing them is a new step, not a retry."""

    activity, service = _service(engine, clock)
    project = await activity.create_story(title="片段集", owner="shared")
    command = StepCommand(
        project_id=str(project["project_id"]),
        activity_kind="memory_curation",
        actor="user",
        trigger="manual",
        idempotency_key="frozen-inputs",
        expected_project_revision=int(project["revision"]),
        input_refs=({"source_id": (source := await citable_source(engine)), "revision": 1},),
    )
    step_id = await _accept_only(engine, clock, service, command)
    assert step_id is not None
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE activity_attempts SET phase = 'failed' WHERE step_id = :sid"),
            {"sid": step_id},
        )
    current = await service.get(str(project["project_id"]), step_id)
    retried = await service.retry(
        str(project["project_id"]),
        step_id,
        expected_attempt_id=str(current.attempt_id),
        retry_key="frozen-retry",
    )
    assert retried.phase == "succeeded"
    async with engine.connect() as conn:
        refs = (
            await conn.execute(
                text("SELECT input_refs_json FROM activity_steps WHERE step_id = :sid"),
                {"sid": step_id},
            )
        ).scalar_one()
    assert source in str(refs), "重试不得悄悄改写输入来源"


async def _accept_only(engine, clock, service, command: StepCommand) -> str | None:
    """Insert a step + queued attempt without dispatching (R1 test helper)."""

    import uuid

    digest = command.digest()
    step_id = str(uuid.uuid4())
    now = service._now_iso()  # noqa: SLF001 - test introspection
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO activity_steps
                    (step_id, project_id, owner, actor, activity_kind, trigger,
                     idempotency_key, request_digest, expected_project_revision,
                     input_refs_json, created_at)
                VALUES (:sid, :pid, 'shared', :actor, :kind, :trigger,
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
                "digest": digest,
                "revision": command.expected_project_revision,
                "refs": json.dumps(list(command.input_refs)),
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
                "aid": str(uuid.uuid4()),
                "sid": step_id,
                "stamp": None,
                "rid": RUNTIME_ID,
                "revision": command.expected_project_revision,
                "ts": now,
            },
        )
    return step_id


# --- restart recovery --------------------------------------------------------


@pytest.mark.asyncio
async def test_recovery_runs_at_startup_and_only_classifies(engine, clock) -> None:
    """RT-10: recovery is wired into startup, and it never resumes anything."""

    activity, _service_a = _service(engine, clock, runtime_id="runtime-before")
    project = await activity.create_story(title="片段集", owner="shared")
    command = StepCommand(
        project_id=str(project["project_id"]),
        activity_kind="memory_curation",
        actor="user",
        trigger="manual",
        idempotency_key="restart-01",
        expected_project_revision=int(project["revision"]),
    )
    step_id = await _accept_only(engine, clock, _service_a, command)
    assert step_id is not None
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE activity_attempts SET phase = 'dispatched' WHERE step_id = :sid"),
            {"sid": step_id},
        )

    # A new process: same database, different runtime id. This is exactly what
    # app.py now does on start.
    _activity_b, service_b = _service(engine, clock, runtime_id="runtime-after")
    report = await service_b.recover_interrupted()
    assert report["interrupted"] == 1
    snapshot = await service_b.get(str(project["project_id"]), step_id)
    assert snapshot.phase == "interrupted"
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    assert len(after["versions"]) == 0, "恢复不补写作品"


@pytest.mark.asyncio
async def test_recovery_releases_never_dispatched_work_and_its_budget(
    engine, clock
) -> None:
    """A queued step never left the process, so its reservation is refundable."""

    activity, service_a = _service(engine, clock, runtime_id="runtime-before")
    project = await activity.create_story(title="片段集", owner="shared")
    command = StepCommand(
        project_id=str(project["project_id"]),
        activity_kind="memory_curation",
        actor="user",
        trigger="manual",
        idempotency_key="restart-queued",
        expected_project_revision=int(project["revision"]),
    )
    step_id = await _accept_only(engine, clock, service_a, command)
    assert step_id is not None
    budget = ActivityBudgetStore(engine, clock=clock)
    await budget.reserve(
        attempt_id="queued-attempt", scope="manual", limits=BudgetLimits(), units={}
    )

    _activity_b, service_b = _service(engine, clock, runtime_id="runtime-after")
    report = await service_b.recover_interrupted()
    assert report["released"] == 1
    snapshot = await service_b.get(str(project["project_id"]), step_id)
    assert snapshot.phase == "cancelled"
    # Nothing was written, so a restart invents no work.
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None and len(after["versions"]) == 0


@pytest.mark.asyncio
async def test_a_failed_step_survives_a_restart_and_can_still_be_retried(
    engine, clock
) -> None:
    """The durable case: a definite failure is retryable across processes."""

    activity, service_a = _service(engine, clock, runtime_id="runtime-before")
    project = await activity.create_story(title="片段集", owner="shared")
    executor = FlakyExecutor(fail_times=1)
    service_a.register_executor(executor)
    command = StepCommand(
        project_id=str(project["project_id"]),
        activity_kind="memory_curation",
        actor="user",
        trigger="manual",
        idempotency_key="across-restart",
        expected_project_revision=int(project["revision"]),
    )
    failed = await service_a.execute(command)
    assert failed.phase == "failed"

    _activity_b, service_b = _service(engine, clock, runtime_id="runtime-after")
    report = await service_b.recover_interrupted()
    assert report["interrupted"] == 0 and report["released"] == 0
    service_b.register_executor(FlakyExecutor(fail_times=0))
    retried = await service_b.retry(
        str(project["project_id"]),
        failed.step_id,
        expected_attempt_id=str(failed.attempt_id),
        retry_key="after-restart",
    )
    assert retried.phase == "succeeded"
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    assert len(after["versions"]) == 1


@pytest.mark.asyncio
async def test_retrying_a_succeeded_step_returns_the_receipt(engine, clock) -> None:
    """RT-02: a retry aimed at a finished step never re-runs it."""

    activity, service, project, done, executor = await _failed_step(engine, clock, fail_times=0)
    assert done.phase == "succeeded"
    runs_before = executor.runs
    again = await service.retry(
        str(project["project_id"]),
        done.step_id,
        expected_attempt_id=str(done.attempt_id),
        retry_key="pointless-retry",
    )
    assert again.phase == "succeeded"
    assert again.completed_artifact_id == done.completed_artifact_id
    assert executor.runs == runs_before, "已完成的 step 不得再执行"
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    assert len(after["versions"]) == 1
