"""The `project.step.*` commands must actually be reachable over IPC.

This file exists because of a bug it was written after: `CoreContext` accepted a
``steps`` argument and never assigned it, so every ``project.step.*`` command
raised ``AttributeError`` instead of answering. Nothing caught it because the
step tests all drove the service directly, and "the enum has the value" plus
"the handler branch exists" both look like wiring from the outside.

So these tests go through the real request path. A command that is not reachable
is not wired, whatever the enum says.

Also pinned here: a missing runtime answers ``unavailable`` rather than
crashing, because a shell that gets an ``AttributeError`` mid-handshake will
treat the Core as broken instead of merely unequipped.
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
from sora.application.activity_execution import ActivityStepService, StepCoordinator
from sora.ipc import CoreContext, create_ipc_app
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine


async def citable_source(engine) -> str:
    """一条真实存在的证据行。步边界现在会核它（审计 F-4）。"""

    from sora.cognition.store import CognitionStore

    return await CognitionStore(engine).append_evidence(
        content="测试用的可引用来源", source="test"
    )

TOKEN = "step-ipc-token"
NOW = datetime(2026, 10, 4, 17, 0, tzinfo=UTC)


def _ctx(engine, clock, *, with_steps: bool) -> CoreContext:
    async def health() -> bool:
        return True

    activity = ActivityStore(engine)
    steps = None
    if with_steps:
        steps = ActivityStepService(
            engine,
            activity=activity,
            clock=clock,
            runtime_instance_id="ipc-runtime",
            budget=ActivityBudgetStore(engine, clock=clock),
            budget_limits=BudgetLimits(
                request_count=50, input_tokens=90_000, output_tokens=20_000
            ),
            coordinator=StepCoordinator(),
        )
    return CoreContext(
        token=TOKEN,
        data_dir=str(Path(engine.url.database or ".")),
        health_fn=health,
        activity=activity,
        steps=steps,
        step_coordinator=StepCoordinator() if with_steps else None,
    )


def _client(engine, clock, *, with_steps: bool) -> TestClient:
    return TestClient(create_ipc_app(_ctx(engine, clock, with_steps=with_steps)))


def _call(client: TestClient, type_: str, payload: dict) -> dict:
    """One request over the real transport, the way the shell sends it.

    Goes through the WebSocket handshake rather than a direct handler call on
    purpose: the bug this file exists for was invisible to every test that
    skipped the transport, because the handler branch and the enum entry both
    looked correct while the context never stored the object.
    """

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
        ack = ws.receive_json()
        assert ack["type"] == "hello.ack", ack
        ws.send_json(
            {"v": 1, "id": str(uuid4()), "revision": 0, "type": type_, "payload": payload}
        )
        return ws.receive_json()


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "step-ipc.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


@pytest.mark.asyncio
async def test_execute_get_and_cancel_are_all_reachable(engine, clock) -> None:
    """Every step command answers over the wire, not just in the enum."""

    activity = ActivityStore(engine)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    client = _client(engine, clock, with_steps=True)
    with client:
        created = _call(
            client,
            "project.step.execute",
            {
                "project_id": project["project_id"],
                "activity_kind": "memory_curation",
                "actor": "companion",
                "trigger": "autonomous",
                "idempotency_key": "ipc-1",
                "expected_project_revision": project["revision"],
                # A companion step needs runtime proof; the guard that enforces
                # it is the same one the service uses, not an IPC-specific one.
                "input_refs": [{"source_id": await citable_source(engine), "revision": 1}],
            },
        )
        assert created["type"] == "project.step.state", created["payload"]
        step = created["payload"]["step"]
        assert step["phase"] == "succeeded"
        assert step["completed_artifact_id"] is not None

        fetched = _call(
            client,
            "project.step.get",
            {"project_id": project["project_id"], "step_id": step["step_id"]},
        )
        assert fetched["type"] == "project.step.state"
        assert fetched["payload"]["step"]["step_id"] == step["step_id"]

        cancelled = _call(
            client,
            "project.step.cancel",
            {"project_id": project["project_id"], "step_id": step["step_id"]},
        )
        # A cancel that loses to a committed success keeps the work.
        assert cancelled["payload"]["step"]["phase"] == "succeeded"


@pytest.mark.asyncio
async def test_retry_is_reachable_and_reports_its_reason_code(engine, clock) -> None:
    """`project.step.retry` answers, and a refusal carries a machine-readable code."""

    from sora.application.activity_execution import LocalCurationExecutor

    activity = ActivityStore(engine)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")

    client = _client(engine, clock, with_steps=True)
    with client:
        # Retry against a step that does not exist: a refusal, not a crash.
        missing = _call(
            client,
            "project.step.retry",
            {
                "project_id": project["project_id"],
                "step_id": "no-such-step",
                "expected_attempt_id": "no-such-attempt",
                "retry_key": "k",
            },
        )
        assert missing["type"] == "error"
        assert missing["payload"]["code"] == "step_error"
        # The reason code rides in the message, since ErrorPayload is code+message
        # only and the shell does not branch on codes.
        assert "invalid_request" in missing["payload"]["message"]
    _ = LocalCurationExecutor


@pytest.mark.asyncio
async def test_a_companion_step_without_evidence_is_refused_over_ipc(
    engine, clock,
) -> None:
    """The evidence guard is not bypassable by going through the shell.

    A client could always have skipped a client-side check, so this pins that
    the rule lives where it cannot be skipped.
    """

    activity = ActivityStore(engine)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    client = _client(engine, clock, with_steps=True)
    with client:
        reply = _call(
            client,
            "project.step.execute",
            {
                "project_id": project["project_id"],
                "activity_kind": "memory_curation",
                "actor": "companion",
                "trigger": "autonomous",
                "idempotency_key": "ipc-no-evidence",
                "expected_project_revision": project["revision"],
            },
        )
        assert reply["type"] == "error"
        assert "source_invalidated" in reply["payload"]["message"]
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None and after["versions"] == []


@pytest.mark.asyncio
async def test_a_missing_step_runtime_answers_unavailable(engine, clock) -> None:
    """A shell must be able to tell "not equipped" from "Core is broken"."""

    client = _client(engine, clock, with_steps=False)
    with client:
        reply = _call(
            client,
            "project.step.execute",
            {
                "project_id": "whatever",
                "activity_kind": "memory_curation",
                "idempotency_key": "k",
                "expected_project_revision": 0,
            },
        )
        assert reply["type"] == "error"
        assert reply["payload"]["code"] == "unavailable"
        assert "step runtime" in reply["payload"]["message"]


@pytest.mark.asyncio
async def test_bad_payloads_answer_invalid_request_not_a_crash(engine, clock) -> None:
    """A malformed request is a client error, reported as one."""

    client = _client(engine, clock, with_steps=True)
    with client:
        reply = _call(
            client,
            "project.step.execute",
            {"project_id": "", "activity_kind": "memory_curation", "idempotency_key": ""},
        )
        assert reply["type"] == "error"
        assert "invalid_request" in reply["payload"]["message"]
