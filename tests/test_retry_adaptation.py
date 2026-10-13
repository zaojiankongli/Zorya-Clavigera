"""§17 criterion 5: a failed goal must not fake success by retrying forever.

goals-life §17: 一个目标失败后能记录原因并调整策略，而非伪装成功.

A probe found the shape of the violation before any of this was written. A
deterministic-failure executor, driven through the real service and the real
budget ledger, produced six attempts with **one request digest and one reason
code**: ``retry`` was reissuing a byte-identical request, once per retry key
the caller invented, reserving budget each time. It reads like persistence and
is not one -- nothing changed, so the repetition bought nothing and cost
something.

What is pinned here:

- a step gets a **bounded** number of attempts, and the bound is a code
  constant rather than a parameter the caller supplies each time (a limit the
  caller controls is not a limit);
- the same failure repeating stops the loop **before** the volume bound does,
  because the deterministic failures worth stopping are exactly the ones that
  would otherwise retry forever;
- exhaustion is **loud**: a non-retryable refusal, never a silent stop that
  would leave a caller believing work was still in flight;
- exhausting retries never turns a failure into a success, and never leaves an
  artifact behind.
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
    MAX_SAME_REASON_ATTEMPTS,
    MAX_STEP_ATTEMPTS,
    STEP_REASONS,
    ActivityStepService,
    LocalCurationExecutor,
    StepCommand,
    StepError,
)
from sora.cognition.store import CognitionStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 13, 12, 0, tzinfo=UTC)


class _AlwaysFails(LocalCurationExecutor):
    """A deterministic fault: the same call always fails the same way."""

    kind = "memory_curation"

    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    async def run(self, *, command, project):  # type: ignore[no-untyped-def]
        self.calls += 1
        raise RuntimeError("deterministic failure")


class _CodedFailure(RuntimeError):
    """An executor failure that carries a reason code the service will keep.

    The service reads ``exc.code`` and uses it verbatim when it is in
    ``STEP_REASONS`` (activity_execution.py:1221), which is how a probe can
    make consecutive attempts fail for DIFFERENT reasons -- the only way to
    isolate the count bound from the same-reason bound.
    """

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class _Flaky(LocalCurationExecutor):
    """Fails a fixed number of times, then succeeds -- the transient case."""

    kind = "memory_curation"

    def __init__(self, *, fail_times: int) -> None:
        super().__init__()
        self.remaining = fail_times
        self.calls = 0

    async def run(self, *, command, project):  # type: ignore[no-untyped-def]
        self.calls += 1
        if self.remaining > 0:
            self.remaining -= 1
            raise RuntimeError("transient failure")
        return "她终于把那段情节补完了。"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "retry.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


def _service(engine, clock, executor):  # type: ignore[no-untyped-def]
    activity = ActivityStore(engine)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id="retry-runtime",
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(
            request_count=50, input_tokens=90_000, output_tokens=20_000
        ),
    )
    service.register_executor(executor)
    return activity, service


async def _first_step(engine, clock, executor):  # type: ignore[no-untyped-def]
    activity, service = _service(engine, clock, executor)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="注定失败的项目", owner="companion")
    src = await CognitionStore(engine).append_evidence(content="来源", source="test")
    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="memory_curation",
            actor="companion",
            trigger="autonomous",
            idempotency_key=f"retry-first-{executor.calls}",
            expected_project_revision=int(project["revision"]),
            input_refs=({"source_id": src, "revision": 1},),
        )
    )
    return activity, service, project, snapshot


async def _attempts(engine, step_id: str) -> list[tuple]:  # type: ignore[no-untyped-def]
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT attempt_no, phase, reason_code FROM activity_attempts "
                    "WHERE step_id = :sid ORDER BY attempt_no"
                ),
                {"sid": step_id},
            )
        ).all()
    return [(int(r[0]), str(r[1]), r[2]) for r in rows]


# --- the bounds exist -------------------------------------------------------


def test_the_limits_are_code_constants_not_caller_parameters() -> None:
    """A limit the caller supplies each time is not a limit."""
    assert isinstance(MAX_STEP_ATTEMPTS, int) and MAX_STEP_ATTEMPTS >= 2
    assert isinstance(MAX_SAME_REASON_ATTEMPTS, int) and MAX_SAME_REASON_ATTEMPTS >= 2


def test_exhaustion_is_in_the_closed_reason_vocabulary() -> None:
    """The shell maps reasons without parsing prose, so this must be declared."""
    assert "retry_exhausted" in STEP_REASONS


@pytest.mark.asyncio
async def test_a_step_stops_at_the_attempt_limit(engine, clock) -> None:
    executor = _AlwaysFails()
    _activity, service, project, first = await _first_step(engine, clock, executor)
    assert first.phase == "failed"

    # Retry until the service refuses; the refusal is the assertion, not a
    # crash: an unbounded loop would simply never get here.
    snapshot = first
    refusals = 0
    for i in range(10):
        try:
            snapshot = await service.retry(
                str(project["project_id"]),
                first.step_id,
                expected_attempt_id=str(snapshot.attempt_id),
                retry_key=f"r-{i}",
            )
        except StepError as exc:
            assert exc.code == "retry_exhausted"
            assert exc.retryable is False, (
                "an exhausted step must tell the caller to change approach, "
                "not invite another identical try"
            )
            refusals += 1
            break
    assert refusals == 1
    rows = await _attempts(engine, first.step_id)
    assert len(rows) <= MAX_STEP_ATTEMPTS, f"opened {len(rows)} attempts"
    assert len(rows) >= 2, "the loop must have retried at least once to mean anything"


@pytest.mark.asyncio
async def test_the_same_failure_repeating_stops_the_loop(engine, clock) -> None:
    """The nature gate fires before the volume gate.

    A deterministic fault would otherwise run to the attempt cap paying for
    every pass; here it is stopped the moment repetition itself is the signal.
    """
    executor = _AlwaysFails()
    _activity, service, project, first = await _first_step(engine, clock, executor)
    snapshot = first
    with pytest.raises(StepError) as exc:
        for i in range(MAX_STEP_ATTEMPTS + 3):
            snapshot = await service.retry(
                str(project["project_id"]),
                first.step_id,
                expected_attempt_id=str(snapshot.attempt_id),
                retry_key=f"same-{i}",
            )
    assert exc.value.code == "retry_exhausted"
    rows = await _attempts(engine, first.step_id)
    assert len(rows) == MAX_SAME_REASON_ATTEMPTS, (
        "the same reason repeating should stop the loop at the nature bound, "
        f"not at the volume bound ({MAX_STEP_ATTEMPTS})"
    )
    # And the bound is genuinely tighter than the volume bound, so the test
    # above is not accidentally passing through the other gate.
    assert MAX_SAME_REASON_ATTEMPTS < MAX_STEP_ATTEMPTS


@pytest.mark.asyncio
async def test_the_volume_bound_holds_even_when_the_reason_changes(engine, clock) -> None:
    """The volume bound is independent of the same-reason bound.

    Without this, the two gates would be indistinguishable: raising
    ``MAX_STEP_ATTEMPTS`` alone would change nothing, because the
    same-reason gate always fires first and quietly covers for it. Here the
    reason differs on every attempt, so only the count can stop the loop --
    which is what proves the count gate exists at all.
    """
    reasons = ["provider_failed", "deadline_exceeded", "budget_exhausted", "cancelled"]

    class _VaryingFailure(LocalCurationExecutor):
        kind = "memory_curation"

        def __init__(self) -> None:
            super().__init__()
            self.index = 0
            self.calls = 0

        async def run(self, *, command, project):  # type: ignore[no-untyped-def]
            code = reasons[min(self.index, len(reasons) - 1)]
            self.index += 1
            self.calls += 1
            raise _CodedFailure(code)

    executor = _VaryingFailure()
    _activity, service, project, first = await _first_step(engine, clock, executor)
    assert first.phase == "failed"
    assert first.reason_code == "provider_failed"

    snapshot = first
    with pytest.raises(StepError) as exc:
        for i in range(MAX_STEP_ATTEMPTS + 5):
            snapshot = await service.retry(
                str(project["project_id"]),
                first.step_id,
                expected_attempt_id=str(snapshot.attempt_id),
                retry_key=f"vary-{i}",
            )
    assert exc.value.code == "retry_exhausted"
    rows = await _attempts(engine, first.step_id)
    assert len(rows) == MAX_STEP_ATTEMPTS, (
        "with distinct reasons each time, the count bound must be what stops it"
    )
    assert len({r[2] for r in rows}) > 1, "the probe must really have varied reasons"


@pytest.mark.asyncio
async def test_a_transient_failure_still_gets_its_retry(engine, clock) -> None:
    """The bound must not turn ordinary flakiness into a failure.

    One failure then success is inside every bound, so the product keeps
    working for the case that motivated retries in the first place.
    """
    executor = _Flaky(fail_times=1)
    _activity, service, project, first = await _first_step(engine, clock, executor)
    assert first.phase == "failed"
    retried = await service.retry(
        str(project["project_id"]),
        first.step_id,
        expected_attempt_id=str(first.attempt_id),
        retry_key="transient-1",
    )
    assert retried.phase == "succeeded"
    assert retried.completed_artifact_id is not None


@pytest.mark.asyncio
async def test_exhausting_retries_never_fakes_success(engine, clock) -> None:
    """The point of the whole slice: no artifact, no success, no quiet stop."""
    executor = _AlwaysFails()
    _activity, service, project, first = await _first_step(engine, clock, executor)
    snapshot = first
    with pytest.raises(StepError):
        for i in range(MAX_STEP_ATTEMPTS + 3):
            snapshot = await service.retry(
                str(project["project_id"]),
                first.step_id,
                expected_attempt_id=str(snapshot.attempt_id),
                retry_key=f"fake-{i}",
            )
    final = await service.get(str(project["project_id"]), first.step_id)
    assert final.phase == "failed"
    assert final.completed_artifact_id is None
    async with engine.connect() as conn:
        count = (
            await conn.execute(
                text("SELECT COUNT(*) FROM project_artifacts WHERE project_id = :pid"),
                {"pid": str(project["project_id"])},
            )
        ).scalar_one()
    assert count == 0, "a step that never succeeded must leave no artifact behind"


@pytest.mark.asyncio
async def test_the_replay_marker_is_consulted_before_the_bounds(engine, clock) -> None:
    """A replay must not be charged an attempt, and must not be told it is out.

    Pins the ORDERING, which is the part this slice could get wrong: after the
    staleness check, the replay lookup runs before either bound, so a replay
    can never be answered ``retry_exhausted``.
    """
    import inspect

    from sora.application import activity_execution as mod

    source = inspect.getsource(mod.ActivityStepService.retry)
    # The docstring names the constants too, so search the executable body
    # only -- otherwise the assertion would be reading prose.
    body = source[source.index('"""', source.index('"""') + 3) + 3 :]
    stale_at = body.index('"stale_attempt"')
    replay_at = body.index("retry:{key}")
    volume_at = body.index("MAX_STEP_ATTEMPTS")
    same_at = body.index("MAX_SAME_REASON_ATTEMPTS")
    assert stale_at < replay_at < volume_at < same_at, (
        "order must be staleness -> replay short-circuit -> attempt bound -> "
        "same-reason bound; an idempotent replay answered as a bound failure "
        "would tell a caller it ran out of attempts it never spent"
    )


@pytest.mark.asyncio
async def test_staleness_is_checked_before_the_replay_marker(engine, clock) -> None:
    """The staleness check precedes the replay marker, and that is the contract.

    Once a later attempt exists, naming an older one is refused before the
    replay marker is even consulted: a caller that saw a stale view is told so,
    rather than being handed whatever the marker happens to point at.
    """
    executor = _AlwaysFails()
    _activity, service, project, first = await _first_step(engine, clock, executor)
    assert first.phase == "failed"

    # Write a marker exactly as retry() does, on the next queued attempt, then
    # ask for it back with the same key while still naming attempt no. 1.
    import uuid

    attempt_id = str(uuid.uuid4())
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO activity_attempts "
                "(attempt_id, step_id, attempt_no, phase, reason_code, "
                " runtime_instance_id, expected_project_revision, state_seq, created_at) "
                "VALUES (:aid, :sid, 2, 'queued', :reason, 'probe', 0, 1, :ts)"
            ),
            {
                "aid": attempt_id,
                "sid": first.step_id,
                "reason": "retry:marker-key",
                "ts": NOW.isoformat(),
            },
        )
    with pytest.raises(StepError):
        # Naming attempt no. 1 is stale once no. 2 exists; that check comes
        # first and is itself part of the contract.
        await service.retry(
            str(project["project_id"]),
            first.step_id,
            expected_attempt_id=str(first.attempt_id),
            retry_key="marker-key",
        )


@pytest.mark.asyncio
async def test_the_attempt_count_is_bounded_even_when_keys_are_reinvented(
    engine, clock
) -> None:
    """The bound does not depend on the caller reusing a key.

    Inventing a fresh retry key each time is exactly how an unbounded loop
    looks from outside, so the cap has to hold against it.
    """
    executor = _AlwaysFails()
    _activity, service, project, first = await _first_step(engine, clock, executor)
    snapshot = first
    with pytest.raises(StepError) as exc:
        for i in range(10):
            snapshot = await service.retry(
                str(project["project_id"]),
                first.step_id,
                expected_attempt_id=str(snapshot.attempt_id),
                retry_key=f"fresh-{i}",
            )
    assert exc.value.code == "retry_exhausted"
    assert len(await _attempts(engine, first.step_id)) == MAX_SAME_REASON_ATTEMPTS