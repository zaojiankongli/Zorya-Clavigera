"""B4 R1: one step of her own work is durable, idempotent and honestly bounded.

The design (§11 of companion-step-runtime-design) makes a step/attempt split
precisely so that a retry is a new attempt while a step that already succeeded can
never produce a second version. These tests attack that from the failure side
rather than the happy path:

- RT-01/RT-02 a real artifact, exactly one version, and a replay after a "lost
  response" returns the same artifact instead of running again;
- RT-03 the same key with different inputs is a conflict, not an overwrite;
- RT-05/RT-07 a project that moved on, or a consent that was revoked and
  regranted, refuses the in-flight result;
- RT-09 cancel and success each win in turn, and a cancel that loses to a
  committed success does not delete the artifact;
- RT-10 a restart reclassifies leftover attempts instead of re-dispatching them.

The local executor is the point of R1: it produces a real artifact while touching
no Provider, so these properties are provable offline (zero-Provider rule).
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.activity import ActivityStore
from sora.application.activity_execution import (
    LOCAL_CURATION_KIND,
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

RUNTIME_ID = "runtime-under-test"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "step-runtime.db")
    applied = await apply_migrations(engine)
    assert "0032_activity_step_runtime" in applied
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def steps(engine):
    activity = ActivityStore(engine)
    return activity, ActivityStepService(
        engine,
        activity=activity,
        clock=FakeClock(datetime(2026, 9, 29, 10, 0, tzinfo=UTC)),
        runtime_instance_id=RUNTIME_ID,
    )


async def _make_project(activity: ActivityStore, *, title: str = "片段集") -> dict:
    # ``shared`` is the共同项目 owner and needs no consent gate; the companion
    # owner is exercised separately in the consent tests below.
    return await activity.create_story(title=title, owner="shared")


def _cmd(project: dict, *, key: str = "k1", kind: str = LOCAL_CURATION_KIND) -> StepCommand:
    return StepCommand(
        project_id=str(project["project_id"]),
        activity_kind=kind,
        actor="user",
        trigger="manual",
        idempotency_key=key,
        expected_project_revision=int(project["revision"]),
    )


@pytest.mark.asyncio
async def test_a_step_commits_exactly_one_real_artifact(steps) -> None:
    """RT-01: a local step produces a retrievable artifact, not a status line."""

    activity, service = steps
    project = await _make_project(activity)
    await activity.append_contribution(
        project_id=str(project["project_id"]),
        author="user",
        content="第一章：她把窗台上那盆快死的薄荷救活了。",
    )
    refreshed = await activity.get_project(str(project["project_id"]))
    assert refreshed is not None

    snapshot = await service.execute(_cmd(refreshed))

    assert snapshot.phase == "succeeded"
    assert snapshot.completed_artifact_id is not None
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    # revision advances by exactly one, and the version count grows by one.
    assert int(after["revision"]) == int(refreshed["revision"]) + 1
    assert len(after["versions"]) == len(refreshed["versions"]) + 1
    latest = after["versions"][-1]
    assert latest["artifact_id"] == snapshot.completed_artifact_id
    # The honest limit of a local pass is stated in the artifact itself, so a
    # reader can tell a reorganization from something she read or wrote.
    assert "本地整理" in str(latest["content"])


@pytest.mark.asyncio
async def test_replaying_the_same_key_returns_the_first_result_without_running_again(
    steps,
) -> None:
    """RT-02: lost response + resend must not bill or version twice."""

    activity, service = steps
    project = await _make_project(activity)
    command = _cmd(project, key="ui-action-01")

    first = await service.execute(command)
    second = await service.execute(command)

    assert second.step_id == first.step_id
    assert second.completed_artifact_id == first.completed_artifact_id
    assert second.phase == "succeeded"
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    assert len(after["versions"]) == 1
    assert int(after["revision"]) == int(project["revision"]) + 1
    # get() after the "lost response" converges on the same receipt.
    fetched = await service.get(str(project["project_id"]), first.step_id)
    assert fetched.to_dict() == first.to_dict()


@pytest.mark.asyncio
async def test_concurrent_identical_submits_share_one_step(steps) -> None:
    """同一个请求被并发提交两次：两条都拿到同一条 step，没有人报「找不到」。

    正常路径由预检覆盖；只有「预检没看见、同一刻另一条已经落库」才会走到事务内
    那一段。这里连跑几轮把它撞出来。
    """

    activity, service = steps
    for round_no in range(8):
        project = await _make_project(activity, title=f"并发 {round_no}")
        command = _cmd(project, key=f"conc-{round_no}")
        first, second = await asyncio.gather(
            service.execute(command), service.execute(command)
        )
        assert first.step_id == second.step_id, "两条并发提交落成了两步"
        after = await activity.get_project(str(project["project_id"]))
        assert after is not None
        assert len(after["versions"]) == 1, "同一次请求写了两个版本"


@pytest.mark.asyncio
async def test_the_same_key_with_different_inputs_is_a_conflict(steps) -> None:
    """RT-03: a reused key must not silently overwrite the first request."""

    activity, service = steps
    project = await _make_project(activity)
    await service.execute(_cmd(project, key="shared-key"))

    conflicting = StepCommand(
        project_id=str(project["project_id"]),
        activity_kind=LOCAL_CURATION_KIND,
        actor="user",
        trigger="manual",
        idempotency_key="shared-key",
        expected_project_revision=int(project["revision"]) + 5,
    )
    with pytest.raises(StepError) as excinfo:
        await service.execute(conflicting)
    assert excinfo.value.code == "idempotency_conflict"


@pytest.mark.asyncio
async def test_a_project_that_moved_on_refuses_the_step(steps) -> None:
    """RT-05: expected_project_revision is checked, not assumed."""

    activity, service = steps
    project = await _make_project(activity)
    await activity.append_contribution(
        project_id=str(project["project_id"]), author="user", content="并发写来的内容"
    )
    stale = _cmd(project, key="stale-01")  # still carries the old revision
    with pytest.raises(StepError) as excinfo:
        await service.execute(stale)
    assert excinfo.value.code == "revision_conflict"
    assert excinfo.value.retryable is True
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    # The only version is the one the setup wrote; the refused step added none.
    assert len(after["versions"]) == 1
    assert int(after["revision"]) == int(project["revision"]) + 1


@pytest.mark.asyncio
async def test_a_consent_revoked_before_dispatch_blocks_a_companion_step(steps, engine) -> None:
    """B2's consent gate still governs her own work, now on the step path."""

    activity, service = steps
    with pytest.raises(ValueError):
        await activity.create_story(title="未获授权", owner="companion")
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    await activity.record_companion_consent("revoke")

    command = service.normalize(
        project_id=str(project["project_id"]),
        activity_kind=LOCAL_CURATION_KIND,
        actor="companion",
        idempotency_key="companion-01",
        expected_project_revision=int(project["revision"]),
        input_refs=[{"source_id": await citable_source(engine), "revision": 1}],
    )
    with pytest.raises(StepError) as excinfo:
        await service.execute(command)
    assert excinfo.value.code == "consent_required"
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    assert len(after["versions"]) == 0


@pytest.mark.asyncio
async def test_consent_revoked_and_regranted_does_not_revive_the_stamp(steps, engine) -> None:
    """RT-07/INV-03: a new grant is a new authority, not a resurrection.

    The revoke and re-grant happen *inside* the run, after the stamp was
    captured, which is the race a single up-front consent check would miss.
    """

    activity, service = steps
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")

    class RevokingExecutor(LocalCurationExecutor):
        """Revoke and re-grant mid-run: a new grant, not the old authority."""

        async def run(self, *, command, project):  # type: ignore[no-untyped-def]
            await activity.record_companion_consent("revoke")
            await activity.record_companion_consent("grant")
            return "这篇本该被拒绝的正文"

    service.register_executor(RevokingExecutor())
    # Built through normalize (the path every real caller uses) and carrying a
    # source reference, because a companion completion must have runtime proof.
    command = service.normalize(
        project_id=str(project["project_id"]),
        activity_kind=LOCAL_CURATION_KIND,
        actor="companion",
        idempotency_key="companion-race",
        expected_project_revision=int(project["revision"]),
        input_refs=[{"source_id": await citable_source(engine), "revision": 1}],
    )
    snapshot = await service.execute(command)

    # Consent withdrawal is a *cancellation* in the design's trigger table (§5),
    # not a failure: the user said stop, which is a different promise from "it
    # did not work". R3 introduced the mapping; this assertion was updated then.
    assert snapshot.phase == "cancelled"
    assert snapshot.reason_code == "consent_required"
    assert snapshot.completed_artifact_id is None
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    assert len(after["versions"]) == 0, "撤权后落库的正文就是没发生过"


@pytest.mark.asyncio
async def test_a_cancel_that_loses_to_a_committed_success_keeps_the_artifact(
    steps,
) -> None:
    """RT-09, success first: a late cancel must not delete committed work.

    A cancel is not a deletion. Dropping a legally committed version to honour a
    request that arrived afterwards would be worse than ignoring the request.
    """

    activity, service = steps
    project = await _make_project(activity)
    command = _cmd(project, key="cancel-late")
    done = await service.execute(command)
    assert done.phase == "succeeded"

    late = await service.cancel(str(project["project_id"]), done.step_id)
    assert late.phase == "succeeded"
    assert late.completed_artifact_id == done.completed_artifact_id
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    assert len(after["versions"]) == 1


@pytest.mark.asyncio
async def test_cancelling_a_queued_step_produces_no_artifact(steps) -> None:
    """RT-09, cancel first: the interesting ordering, on a step that never ran.

    A queued step stands in for "accepted but not yet dispatched", which is the
    window a user can actually cancel in.
    """

    activity, service = steps
    project = await _make_project(activity)
    command = _cmd(project, key="cancel-queued")
    step_id = await _accept_only(service, command)
    assert step_id is not None

    cancelled = await service.cancel(str(project["project_id"]), step_id)
    assert cancelled.phase == "cancelled"
    assert cancelled.cancelled is True
    assert cancelled.completed_artifact_id is None
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    assert len(after["versions"]) == 0


async def _accept_only(service: ActivityStepService, command: StepCommand) -> str | None:
    """Insert a step + queued attempt without dispatching it.

    R1's ``execute`` always runs to a terminal state, so a test that needs the
    queued window inserts it the way the service does. Going through the same
    columns keeps this honest: if the accept transaction ever stops writing a
    queued attempt, this helper fails too.
    """

    import uuid

    digest = command.digest()
    step_id = str(uuid.uuid4())
    now = service._now_iso()  # noqa: SLF001 - test introspection
    async with service._engine.begin() as conn:  # noqa: SLF001 - test introspection
        await conn.execute(
            text(
                """
                INSERT INTO activity_steps
                    (step_id, project_id, owner, actor, activity_kind, trigger,
                     idempotency_key, request_digest, expected_project_revision,
                     input_refs_json, created_at)
                VALUES (:sid, :pid, 'user', :actor, :kind, :trigger,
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
                "digest": digest,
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
                "stamp": None,
                "rid": RUNTIME_ID,
                "revision": command.expected_project_revision,
                "ts": now,
            },
        )
    return step_id


@pytest.mark.asyncio
async def test_restart_interrupts_dispatched_work_but_never_redispatches_it(
    engine, steps
) -> None:
    """RT-10/RT-11: a leftover dispatched attempt is not silently retried.

    A dispatched attempt may already have been billed, so recovery marks it
    interrupted and keeps the budget occupied as unknown. It must not resume,
    because "resume" would mean re-issuing a request whose outcome nobody knows.
    """

    activity, _service = steps
    project = await _make_project(activity)
    command = _cmd(project, key="restart-01")
    step_id = await _accept_only(_service, command)
    assert step_id is not None
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE activity_attempts SET phase = 'dispatched' WHERE step_id = :sid"),
            {"sid": step_id},
        )

    # A new Core process: different runtime id, same database.
    fresh = ActivityStepService(
        engine,
        activity=activity,
        clock=FakeClock(datetime(2026, 9, 29, 11, 0, tzinfo=UTC)),
        runtime_instance_id="runtime-after-restart",
    )
    report = await fresh.recover_interrupted()
    assert report["interrupted"] == 1

    snapshot = await fresh.get(str(project["project_id"]), step_id)
    assert snapshot.phase == "interrupted"
    assert snapshot.reason_code == "interrupted"
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    assert len(after["versions"]) == 0, "中断的一步不补写作品"


@pytest.mark.asyncio
async def test_a_second_live_attempt_cannot_exist_for_one_step(steps) -> None:
    """RT-04: the live-attempt invariant is in SQLite, not only in Python."""

    activity, service = steps
    project = await _make_project(activity)
    step_id = await _accept_only(service, _cmd(project, key="single-live"))
    assert step_id is not None
    import uuid

    with pytest.raises(Exception):  # noqa: B017 - the driver error type is not worth pinning
        async with service._engine.begin() as conn:  # noqa: SLF001 - test introspection
            await conn.execute(
                text(
                    """
                    INSERT INTO activity_attempts
                        (attempt_id, step_id, attempt_no, phase, runtime_instance_id,
                         expected_project_revision, state_seq, created_at)
                    VALUES (:aid, :sid, 2, 'queued', :rid, 0, 1, :ts)
                    """
                ),
                {
                    "aid": str(uuid.uuid4()),
                    "sid": step_id,
                    "rid": RUNTIME_ID,
                    "ts": service._now_iso(),  # noqa: SLF001 - test introspection
                },
            )


@pytest.mark.asyncio
async def test_a_failed_executor_never_looks_like_a_success(steps) -> None:
    """RT-13: failure must be a failed attempt, not a success with no artifact."""

    activity, service = steps

    class BrokenExecutor:
        kind = LOCAL_CURATION_KIND

        async def run(self, *, command, project):  # type: ignore[no-untyped-def]
            raise RuntimeError("provider exploded")

    service.register_executor(BrokenExecutor())
    project = await _make_project(activity)
    snapshot = await service.execute(_cmd(project, key="broken-01"))

    assert snapshot.phase == "failed"
    assert snapshot.completed_artifact_id is None
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    assert len(after["versions"]) == 0


@pytest.mark.asyncio
async def test_an_empty_draft_is_a_failure_not_a_completion(steps) -> None:
    """A step that produced nothing has produced nothing; do not record it as done."""

    activity, service = steps

    class EmptyExecutor:
        kind = LOCAL_CURATION_KIND

        async def run(self, *, command, project):  # type: ignore[no-untyped-def]
            return "   "

    service.register_executor(EmptyExecutor())
    project = await _make_project(activity)
    snapshot = await service.execute(_cmd(project, key="empty-01"))
    assert snapshot.phase == "failed"
    assert snapshot.completed_artifact_id is None


@pytest.mark.asyncio
async def test_normalize_rejects_bad_requests_before_any_row_is_written(steps) -> None:
    """Type/shape errors never reach the point of being recorded as an attempt."""

    activity, service = steps
    project = await _make_project(activity)
    pid = str(project["project_id"])
    base = {
        "project_id": pid,
        "activity_kind": LOCAL_CURATION_KIND,
        "idempotency_key": "n-1",
        "expected_project_revision": int(project["revision"]),
    }
    for override, fragment in (
        ({"project_id": "  "}, "project_id"),
        ({"activity_kind": "no_such_kind"}, "unknown activity kind"),
        ({"idempotency_key": ""}, "idempotency_key"),
        ({"expected_project_revision": -1}, "expected_project_revision"),
        ({"expected_project_revision": "x"}, "expected_project_revision"),
        ({"input_refs": [{"revision": 1}]}, "source_id"),
    ):
        with pytest.raises(StepError) as excinfo:
            service.normalize(**{**base, **override})
        assert excinfo.value.code == "invalid_request", override
        assert fragment in str(excinfo.value), override

    async with service._engine.connect() as conn:  # noqa: SLF001 - test introspection
        count = (await conn.execute(text("SELECT COUNT(*) FROM activity_steps"))).scalar_one()
    assert int(count) == 0
    _ = activity


@pytest.mark.asyncio
async def test_the_snapshot_never_leaks_the_authority_stamp(steps) -> None:
    """The stamp is a runtime guard; a client must not be able to hold it."""

    activity, service = steps
    project = await _make_project(activity)
    snapshot = await service.execute(_cmd(project, key="no-stamp"))
    payload = snapshot.to_dict()
    assert set(payload) == {
        "step_id",
        "project_id",
        "activity_kind",
        # §6's two axes: `mode` is who took part, `cost` is how the work was
        # done. Both derived, neither carrying an authority of its own. Listed
        # here rather than tolerated by a looser assertion, because this key
        # set is the pin that stops a stamp from ever being published.
        "mode",
        "cost",
        "trigger",
        "phase",
        "reason_code",
        "attempt_id",
        "attempt_no",
        "completed_artifact_id",
        "project_revision",
        "created_at",
        "ended_at",
        "cancelled",
        # B4 收尾: attempt-scoped partial output; additive, never an authority.
        "checkpoint",
    }
    assert not any("consent" in key or "runtime" in key for key in payload)