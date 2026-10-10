"""Reconnect must not mean "you missed some" (design §9, multi-window M1).

A window that was disconnected misses `project.step.state` broadcasts. The
contract is that it can find out what it missed — and, just as importantly, that
it can tell when it did *not* get everything.

Deliberately not an event log: SQLite is the single source of truth, so a second
copy of step history would be a thing that can disagree with the first. These
tests therefore pin the query semantics rather than a stream:

- a catch-up returns exactly the steps that finished after the watermark;
- ``has_more`` is truthful — a truncated page is visible, not silent;
- ``watermark`` advances so paging terminates instead of looping;
- a step still running is not catch-up material (no ``ended_at`` yet);
- the payload is the same shape as the live broadcast, so a client that merges
  the two cannot tell them apart;
- a window with no emitter attached can still catch up, because the query never
  depended on having seen the event.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from starlette.testclient import TestClient

from sora.application.activity import ActivityStore
from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import ActivityStepService, StepCommand
from sora.ipc import CoreContext, create_ipc_app
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

TOKEN = "catchup-token"
BASE = datetime(2026, 10, 4, 18, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "catchup.db")
    applied = await apply_migrations(engine)
    assert "0033_step_catchup_index" in applied
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(BASE)


def _kit(engine, clock, recorder=None):
    activity = ActivityStore(engine)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id="catchup-runtime",
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(request_count=99, input_tokens=90_000, output_tokens=20_000),
    )
    if recorder is not None:
        service.set_emitter(recorder)
    return activity, service


def _command(project: dict, key: str) -> StepCommand:
    return StepCommand(
        project_id=str(project["project_id"]),
        activity_kind="memory_curation",
        actor="user",
        trigger="manual",
        idempotency_key=key,
        expected_project_revision=int(project["revision"]),
    )


async def _seed(activity: ActivityStore, clock: FakeClock, count: int) -> list[dict]:
    """One finished step per project, spaced in time so paging is meaningful."""

    await activity.record_companion_consent("grant")
    projects = []
    for index in range(count):
        project = await activity.create_story(title=f"小说{index}", owner="companion")
        projects.append(project)
        clock.advance(minutes=1)
    return projects


@pytest.mark.asyncio
async def test_nothing_finished_yields_an_empty_page(engine, clock) -> None:
    activity, service = _kit(engine, clock)
    await activity.record_companion_consent("grant")
    page = await service.list_recent()
    assert page["steps"] == []
    assert page["has_more"] is False
    assert page["watermark"] == {"ended_at": None, "row_id": None}


@pytest.mark.asyncio
async def test_a_finished_step_is_returned_with_the_live_payload_shape(
    engine, clock
) -> None:
    """A client must not need two parsers for the same fact."""

    recorder_calls: list[dict] = []

    async def emitter(_type: str, payload: dict) -> None:
        recorder_calls.append(payload)

    activity, service = _kit(engine, clock, emitter)
    projects = await _seed(activity, clock, 1)
    live = await service.execute(_command(projects[0], "c1"))
    assert recorder_calls, "广播应已发生"

    page = await service.list_recent()
    assert len(page["steps"]) == 1
    assert set(page["steps"][0]) == set(live.to_dict()), "补发与广播必须是同一形状"
    assert page["steps"][0]["step_id"] == live.step_id
    assert page["steps"][0]["phase"] == "succeeded"


@pytest.mark.asyncio
async def test_catch_up_returns_only_what_finished_after_the_watermark(
    engine, clock
) -> None:
    activity, service = _kit(engine, clock)
    projects = await _seed(activity, clock, 3)

    await service.execute(_command(projects[0], "c1"))
    first_page = await service.list_recent()
    assert len(first_page["steps"]) == 1
    watermark = first_page["watermark"]
    assert watermark["ended_at"] is not None and isinstance(watermark["row_id"], int)

    # Two more finish after the client last looked.
    await service.execute(_command(projects[1], "c2"))
    await service.execute(_command(projects[2], "c3"))

    missed = await service.list_recent(
        since=watermark["ended_at"], since_row_id=watermark["row_id"]
    )
    assert len(missed["steps"]) == 2, "断线期间完成的都要补齐"
    assert missed["has_more"] is False
    assert {s["step_id"] for s in missed["steps"]}.isdisjoint(
        {s["step_id"] for s in first_page["steps"]}
    )


@pytest.mark.asyncio
async def test_a_truncated_page_says_so_instead_of_pretending(engine, clock) -> None:
    """The failure this prevents: a client that believes it caught up."""

    activity, service = _kit(engine, clock)
    projects = await _seed(activity, clock, 4)
    for index, project in enumerate(projects):
        await service.execute(_command(project, f"c{index}"))

    page = await service.list_recent(limit=2)
    assert len(page["steps"]) == 2
    assert page["has_more"] is True, "截断必须是可见的，否则就是撒谎"

    # Paging on the watermark terminates instead of looping forever.
    seen: set[str] = set()
    mark: dict = {"ended_at": None, "row_id": None}
    for _ in range(5):
        nxt = await service.list_recent(
            since=mark["ended_at"], since_row_id=mark["row_id"], limit=2
        )
        seen.update(s["step_id"] for s in nxt["steps"])
        mark = nxt["watermark"]
        if not nxt["has_more"]:
            break
    assert len(seen) == 4, "翻页必须把四个都取到且不重复"
    tail = await service.list_recent(since=mark["ended_at"], since_row_id=mark["row_id"])
    assert not tail["steps"]


@pytest.mark.asyncio
async def test_a_running_step_is_not_yet_catch_up_material(engine, clock) -> None:
    """No ``ended_at``, no catch-up entry -- it has not finished."""

    activity, service = _kit(engine, clock)
    projects = await _seed(activity, clock, 1)

    import uuid

    from sqlalchemy import text

    command = _command(projects[0], "pending")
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
                VALUES (:aid, :sid, 1, 'running', :stamp, :rid, :revision, 2, :ts)
                """
            ),
            {
                "aid": str(uuid.uuid4()),
                "sid": step_id,
                "stamp": stamp.to_json(),
                "rid": "catchup-runtime",
                "revision": command.expected_project_revision,
                "ts": now,
            },
        )
    page = await service.list_recent()
    assert page["steps"] == []


@pytest.mark.asyncio
async def test_catch_up_can_be_scoped_to_one_project(engine, clock) -> None:
    activity, service = _kit(engine, clock)
    projects = await _seed(activity, clock, 2)
    for index, project in enumerate(projects):
        await service.execute(_command(project, f"c{index}"))

    scoped = await service.list_recent(project_id=str(projects[0]["project_id"]))
    assert len(scoped["steps"]) == 1
    assert scoped["steps"][0]["project_id"] == str(projects[0]["project_id"])


@pytest.mark.asyncio
async def test_a_window_with_no_events_still_catches_up(engine, clock) -> None:
    """The query never depended on having seen the broadcast."""

    activity, service = _kit(engine, clock, None)  # no emitter at all
    projects = await _seed(activity, clock, 1)
    await service.execute(_command(projects[0], "silent"))
    page = await service.list_recent()
    assert len(page["steps"]) == 1
    assert page["steps"][0]["phase"] == "succeeded"


@pytest.mark.asyncio
async def test_preempted_and_failed_steps_are_catchable_too(engine, clock) -> None:
    """A client learns about interruptions, not only successes."""

    from sora.application.activity_execution import LocalCurationExecutor, StepCoordinator

    class Broken(LocalCurationExecutor):
        async def run(self, *, command, project):  # type: ignore[no-untyped-def]
            raise RuntimeError("nope")

    activity, service = _kit(engine, clock)
    service.register_executor(Broken())
    projects = await _seed(activity, clock, 1)
    coordinator = StepCoordinator()
    service._coordinator = coordinator  # noqa: SLF001 - wiring the guard directly

    failed = await service.execute(_command(projects[0], "boom"))
    assert failed.phase == "failed"
    page = await service.list_recent()
    assert len(page["steps"]) == 1
    assert page["steps"][0]["phase"] == "failed"
    assert page["steps"][0]["reason_code"] == "provider_failed"


@pytest.mark.asyncio
async def test_the_command_is_reachable_over_the_wire(engine, clock) -> None:
    """Same lesson as the earlier IPC file: unreachable is not wired."""

    activity, service = _kit(engine, clock)
    projects = await _seed(activity, clock, 1)
    await service.execute(_command(projects[0], "wire"))

    async def health() -> bool:
        return True

    ctx = CoreContext(
        token=TOKEN,
        data_dir=str(Path(engine.url.database or ".")),
        health_fn=health,
        activity=activity,
        steps=service,
    )
    client = TestClient(create_ipc_app(ctx))
    with client:
        with client.websocket_connect("/ws") as ws:
            ws.send_json(
                {
                    "v": 1,
                    "id": str(uuid4()),
                    "revision": 0,
                    "type": "auth",
                    "payload": {"token": TOKEN},
                }
            )
            assert ws.receive_json()["type"] == "hello.ack"
            ws.send_json(
                {
                    "v": 1,
                    "id": str(uuid4()),
                    "revision": 0,
                    "type": "project.step.list",
                    "payload": {"limit": 10},
                }
            )
            reply = ws.receive_json()
    assert reply["type"] == "project.step.list"
    assert len(reply["payload"]["steps"]) == 1
    assert reply["payload"]["has_more"] is False


@pytest.mark.asyncio
async def test_the_catchup_index_matches_the_query_it_serves(engine) -> None:
    """The index must match the query's shape, or it is only write overhead.

    Checked against the live schema rather than a comment, because an index that
    does not match the WHERE clause is the most expensive kind of no-op.
    """

    from sqlalchemy import text

    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT sql FROM sqlite_master WHERE name = 'ix_activity_attempts_ended'"
                )
            )
        ).all()
    assert rows, "0033 必须真的建出索引"
    ddl = str(rows[0][0])
    assert "activity_attempts" in ddl
    assert "ended_at" in ddl
    # Partial: queued/running attempts never enter the index at all, which is
    # what keeps a busy step table from bloating it.
    assert "WHERE" in ddl and "ended_at IS NOT NULL" in ddl


def test_the_shell_has_no_cursor_recovery_wired_e7_downgrade() -> None:
    """E7 (2026-10-10): the watermark catch-up is downgraded, not wired.

    The contract above stays in Core with these tests; the shell's reconnect
    recovery is the ``latest`` re-read (R6's rule: the query, not an event
    log, is the recovery path). Wiring a cursor consumer is a product
    decision that must overturn
    docs/compose/spec/watermark-downgrade-decision-20261010.md in a new
    slice -- this pin exists so the wiring cannot happen silently.
    """

    shell_src = Path(__file__).resolve().parents[1] / "shell" / "src"
    offenders = [
        str(path.relative_to(shell_src))
        for path in sorted(shell_src.rglob("*"))
        if path.suffix in {".ts", ".vue"} and "watermark" in path.read_text(encoding="utf-8")
    ]
    assert not offenders, offenders

    companion = (shell_src / "composables" / "useCompanion.ts").read_text(encoding="utf-8")
    start = companion.index("async function refreshRecentSteps")
    recovery = companion[start : companion.index("function reconcileSteps", start)]
    assert '"project.step.list", { latest: 8 }' in recovery
    assert "since" not in recovery and "watermark" not in recovery
