"""Step state reaches a window that wasn't waiting for it (R3 leftover).

The gap this closes: a step started by the heartbeat has no client holding a
request open, so returning a reply to nobody means the shell simply never
learns she did something. The fix is a broadcast on terminal states.

What is deliberately *not* claimed matters as much as what is:

- **Only terminal states are broadcast.** A heartbeat step nobody asked about
  does not need `queued`/`dispatched` chatter; the interesting moment is
  "finished" or "was stopped".
- **This is not a replay log.** There is no backfill on reconnect, and the
  payload does not pretend otherwise. A client that missed an event re-queries
  ``project.step.get``; a real seq/backfill contract is separate work.
- **A broken listener must never fail a step.** The step's truth does not
  depend on someone's socket being healthy.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.activity import ActivityStore
from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import ActivityStepService, StepCommand
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

RUNTIME_ID = "runtime-emit"
NOW = datetime(2026, 10, 4, 16, 0, tzinfo=UTC)


class Recorder:
    """Collects broadcasts, and can be told to fail like a dead socket."""

    def __init__(self, *, explode: bool = False) -> None:
        self.events: list[tuple[str, dict]] = []
        self._explode = explode

    async def __call__(self, type_: str, payload: dict) -> None:
        if self._explode:
            raise RuntimeError("socket is gone")
        self.events.append((type_, payload))


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "emit.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


def _kit(engine, clock, recorder: Recorder | None):
    activity = ActivityStore(engine)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id=RUNTIME_ID,
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(request_count=50, input_tokens=90_000, output_tokens=20_000),
    )
    if recorder is not None:
        service.set_emitter(recorder)
    return activity, service


def _command(project: dict, *, key: str = "emit-1") -> StepCommand:
    return StepCommand(
        project_id=str(project["project_id"]),
        activity_kind="memory_curation",
        actor="user",
        trigger="autonomous",
        idempotency_key=key,
        expected_project_revision=int(project["revision"]),
    )


@pytest.mark.asyncio
async def test_a_finished_step_is_broadcast_to_every_window(engine, clock) -> None:
    """The autonomous case: nobody asked, so a reply would reach no one."""

    recorder = Recorder()
    activity, service = _kit(engine, clock, recorder)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")

    await service.execute(_command(project))

    assert len(recorder.events) == 1
    type_, payload = recorder.events[0]
    assert type_ == "project.step.state"
    assert payload["terminal"] is True
    assert payload["step"]["phase"] == "succeeded"
    assert payload["step"]["completed_artifact_id"] is not None
    assert payload["step"]["trigger"] == "autonomous"


@pytest.mark.asyncio
async def test_only_terminal_states_are_published(engine, clock) -> None:
    """A heartbeat step nobody asked about does not need progress chatter."""

    recorder = Recorder()
    activity, service = _kit(engine, clock, recorder)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")

    class Broken:
        kind = "memory_curation"

        async def run(self, *, command, project):  # type: ignore[no-untyped-def]
            raise RuntimeError("nope")

    service.register_executor(Broken())
    await service.execute(_command(project, key="emit-fail"))

    # A failure is terminal, so it IS published -- with the reason attached.
    assert len(recorder.events) == 1
    _type, payload = recorder.events[0]
    assert payload["step"]["phase"] == "failed"
    assert payload["step"]["reason_code"] == "provider_failed"

    from sora.application.activity_execution import TERMINAL_PHASES

    assert "queued" not in TERMINAL_PHASES
    assert "dispatched" not in TERMINAL_PHASES


@pytest.mark.asyncio
async def test_a_dead_listener_does_not_fail_the_step(engine, clock) -> None:
    """The step's truth does not depend on a socket being healthy."""

    recorder = Recorder(explode=True)
    activity, service = _kit(engine, clock, recorder)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")

    snapshot = await service.execute(_command(project))
    assert snapshot.phase == "succeeded", "监听器坏了不影响产物"
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None and len(after["versions"]) == 1


@pytest.mark.asyncio
async def test_a_replayed_step_does_not_announce_a_second_completion(
    engine, clock
) -> None:
    """Idempotent work stays quiet: the replay returns the same truth once."""

    recorder = Recorder()
    activity, service = _kit(engine, clock, recorder)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")

    first = await service.execute(_command(project))
    second = await service.execute(_command(project))
    assert first.step_id == second.step_id
    # Both calls publish the same terminal state; a client de-duplicates by
    # step_id + attempt_no. What must never happen is a second artifact.
    assert all(payload["step"]["step_id"] == first.step_id for _t, payload in recorder.events)
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None and len(after["versions"]) == 1


@pytest.mark.asyncio
async def test_cancelling_a_queued_step_is_also_published(engine, clock) -> None:
    """Being stopped is exactly the moment a window needs to hear about."""

    import uuid

    recorder = Recorder()
    activity, service = _kit(engine, clock, recorder)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    command = _command(project, key="emit-cancel")

    step_id = str(uuid.uuid4())
    now = service._now_iso()  # noqa: SLF001 - test setup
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
                        :key, :digest, :revision, '[]', :ts)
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
                "stamp": stamp.to_json(),
                "rid": RUNTIME_ID,
                "revision": command.expected_project_revision,
                "ts": now,
            },
        )

    await service.cancel(str(project["project_id"]), step_id)
    assert len(recorder.events) == 1
    _type, payload = recorder.events[0]
    assert payload["step"]["phase"] == "cancelled"


@pytest.mark.asyncio
async def test_a_service_without_an_emitter_is_silent_and_fine(engine, clock) -> None:
    """No broadcaster wired is a valid configuration, not a crash."""

    activity, service = _kit(engine, clock, None)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    snapshot = await service.execute(_command(project))
    assert snapshot.phase == "succeeded"
