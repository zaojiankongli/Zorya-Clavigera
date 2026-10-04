"""R12: the autonomy switch and budget are runtime-writable, with evidence.

Until this slice the only way to stop her mid-session was to edit
``SORA_AUTONOMY_ENABLED`` and restart Core. The properties pinned here:

- **A disable is an event, not an absence.** The ledger row exists, carries its
  evidence, and survives a restart -- a re-launch must not silently re-enable
  spending the user stopped.
- **Disabling preempts the step in flight** through the same coordinator a user
  turn uses: the attempt ends ``interrupted`` (not ``failed``, not
  ``cancelled``), its reservation stays ``unknown``, and the project stays
  active.
- **A budget change never refunds.** Held reservations keep their encumbrance;
  lowering a cap below current holdings refuses the *next* step instead of
  pretending the spend already made came back.
- **The diagnostic answers for the configuration that is running.** Changing
  the environment after start must not move what ``autonomy.status`` reports
  (the R10 failure mode), and a configure receipt must agree with the status
  that follows it.
- **Enabling at runtime actually starts the heartbeat.** A switch that flips a
  flag nothing reads is a lie with extra steps.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
import pytest_asyncio
from starlette.testclient import TestClient

from sora.application.activity import ActivityStore
from sora.application.activity_autonomy import AutonomyPolicy
from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import ActivityStepService, StepCommand, StepCoordinator
from sora.application.autonomy_config import (
    AutonomyConfigStore,
    heartbeat_should_run,
    normalize_budget_dimension,
    normalize_hours,
)
from sora.ipc import CoreContext, create_ipc_app
from sora.ipc.server import handle_command
from sora.ports.clock import FakeClock
from sora.protocol.messages import Envelope
from sora.store import apply_migrations, create_engine, dispose_engine


async def citable_source(engine) -> str:
    """一条真实存在的证据行。步边界现在会核它（审计 F-4）。"""

    from sora.cognition.store import CognitionStore

    return await CognitionStore(engine).append_evidence(
        content="测试用的可引用来源", source="test"
    )

TOKEN = "autonomy-config-token"
NOW = datetime(2026, 10, 4, 15, 0, tzinfo=UTC)
BASE_POLICY = AutonomyPolicy(enabled=False, allowed_start_hour=9, allowed_end_hour=22)
BASE_BUDGET = BudgetLimits(request_count=20, input_tokens=40_000, output_tokens=8_000)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "autonomy-config.db")
    applied = await apply_migrations(engine)
    assert "0034_autonomy_config_ledger" in applied
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


@pytest_asyncio.fixture
async def config_store(engine, clock):
    return AutonomyConfigStore(engine, clock=clock)


# --- fold semantics -------------------------------------------------------


@pytest.mark.asyncio
async def test_empty_ledger_leaves_env_base_unchanged(config_store) -> None:
    """No decisions recorded: env defaults are the whole truth, still off."""

    effective = await config_store.effective(BASE_POLICY, BASE_BUDGET)
    assert effective.policy == BASE_POLICY
    assert effective.budget == BASE_BUDGET
    assert effective.last_event is None


@pytest.mark.asyncio
async def test_recorded_decision_becomes_effective_and_survives_restart(
    tmp_path: Path, clock
) -> None:
    """The user's last word outlives the process that recorded it."""

    db_path = tmp_path / "persist.db"
    first = await create_engine(db_path)
    await apply_migrations(first)
    store = AutonomyConfigStore(first, clock=clock)
    await store.record(
        enabled=True,
        allowed_start_hour=8,
        allowed_end_hour=23,
        request_count=5,
        input_tokens=1_000,
        output_tokens=500,
    )
    await dispose_engine(first)

    second = await create_engine(db_path)
    try:
        reopened = AutonomyConfigStore(second, clock=clock)
        effective = await reopened.effective(BASE_POLICY, BASE_BUDGET)
        assert effective.policy.enabled is True
        assert (effective.policy.allowed_start_hour, effective.policy.allowed_end_hour) == (8, 23)
        assert effective.budget.request_count == 5
        assert effective.last_event is not None and effective.last_event.enabled is True
    finally:
        await dispose_engine(second)


@pytest.mark.asyncio
async def test_omitted_budget_dimensions_inherit(config_store) -> None:
    """A decision about the switch must not silently unbound the budget.

    ``None`` in a budget dimension means "not part of this decision", which is
    the only reading that cannot turn an unspecified cap into "unlimited".
    """

    store = config_store
    await store.record(enabled=True, allowed_start_hour=9, allowed_end_hour=22)
    effective = await store.effective(BASE_POLICY, BASE_BUDGET)
    assert effective.policy.enabled is True
    assert effective.budget == BASE_BUDGET

    await store.record(enabled=True, allowed_start_hour=9, allowed_end_hour=22, request_count=3)
    effective = await store.effective(BASE_POLICY, BASE_BUDGET)
    assert effective.budget.request_count == 3
    # The dimensions the second decision did not mention keep their values.
    assert effective.budget.input_tokens == BASE_BUDGET.input_tokens
    assert effective.budget.output_tokens == BASE_BUDGET.output_tokens


@pytest.mark.asyncio
async def test_disable_after_enable_flips_back(config_store) -> None:
    """A stop is a real event: the fold resolves to the latest decision."""

    store = config_store
    await store.record(enabled=True, allowed_start_hour=9, allowed_end_hour=22)
    await store.record(enabled=False, allowed_start_hour=9, allowed_end_hour=22)
    effective = await store.effective(BASE_POLICY, BASE_BUDGET)
    assert effective.policy.enabled is False
    assert effective.last_event is not None and effective.last_event.enabled is False


# --- validation -----------------------------------------------------------


def test_hours_must_be_a_pair_or_absent() -> None:
    with pytest.raises(ValueError, match="pair"):
        normalize_hours(9, None, current_start=9, current_end=22)
    with pytest.raises(ValueError, match="pair"):
        normalize_hours(None, 22, current_start=9, current_end=22)


def test_hours_reject_out_of_range_and_empty_window() -> None:
    with pytest.raises(ValueError, match="out of range"):
        normalize_hours(24, 22, current_start=9, current_end=22)
    with pytest.raises(ValueError, match="out of range"):
        normalize_hours(-1, 22, current_start=9, current_end=22)
    # start == end reads as an always-empty window in allows_hour(); a user who
    # configured "never" should have to say so by disabling, not by a typo.
    with pytest.raises(ValueError, match="empty"):
        normalize_hours(9, 9, current_start=9, current_end=22)


def test_hours_none_keeps_current() -> None:
    assert normalize_hours(None, None, current_start=9, current_end=22) == (9, 22)


def test_budget_dimension_validation() -> None:
    assert normalize_budget_dimension(0, "request_count") == 0  # zero is a decision
    with pytest.raises(ValueError, match="negative"):
        normalize_budget_dimension(-1, "request_count")
    with pytest.raises(ValueError, match="integer"):
        normalize_budget_dimension("20", "request_count")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="integer"):
        normalize_budget_dimension(True, "request_count")  # a bool is not a cap


def test_heartbeat_should_run_truth_table() -> None:
    assert heartbeat_should_run(False, BASE_POLICY) is False
    assert heartbeat_should_run(True, BASE_POLICY) is True
    enabled = AutonomyPolicy(enabled=True)
    assert heartbeat_should_run(False, enabled) is True
    assert heartbeat_should_run(True, enabled) is True


# --- the write entrance over the real transport ---------------------------


def _ctx(
    engine, clock, *, policy: AutonomyPolicy | None, budget: BudgetLimits | None
) -> CoreContext:
    async def health() -> bool:
        return True

    activity = ActivityStore(engine)
    coordinator = StepCoordinator()
    steps = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id="config-runtime",
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=budget,
        coordinator=coordinator,
    )
    return CoreContext(
        token=TOKEN,
        data_dir=str(Path(engine.url.database or ".")),
        health_fn=health,
        activity=activity,
        steps=steps,
        step_coordinator=coordinator,
        autonomy_policy=policy,
        autonomy_budget=budget,
        autonomy_config=AutonomyConfigStore(engine, clock=clock),
    )


def _client(ctx: CoreContext) -> TestClient:
    return TestClient(create_ipc_app(ctx))


def _ws_call(client: TestClient, type_: str, payload: dict) -> dict:
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {"v": 1, "id": str(uuid4()), "revision": 0, "type": "auth", "payload": {"token": TOKEN}}
        )
        ack = ws.receive_json()
        assert ack["type"] == "hello.ack", ack
        ws.send_json({"v": 1, "id": str(uuid4()), "revision": 0, "type": type_, "payload": payload})
        return ws.receive_json()


@pytest.mark.asyncio
async def test_configure_round_trip_and_status_agree(engine, clock) -> None:
    """A configure receipt and the status that follows it say the same thing."""

    ctx = _ctx(engine, clock, policy=BASE_POLICY, budget=BASE_BUDGET)
    client = _client(ctx)
    with client:
        reply = _ws_call(
            client,
            "autonomy.configure",
            {"enabled": True, "allowed_start_hour": 8, "allowed_end_hour": 23},
        )
        assert reply["type"] == "autonomy.state", reply
        assert reply["payload"]["enabled"] is True
        assert reply["payload"]["last_event"]["enabled"] is True
        assert reply["payload"]["policy"]["allowed_start_hour"] == 8

        status = _ws_call(client, "autonomy.status", {})
        assert status["type"] == "autonomy.state", status
        assert status["payload"]["enabled"] is True
        assert status["payload"]["last_event"] == reply["payload"]["last_event"]


@pytest.mark.asyncio
async def test_status_ignores_environment_changes_after_start(
    engine, clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The R10 failure mode: a diagnostic that re-reads env reports a policy
    nothing is using. The captured policy is the one true answer."""

    ctx = _ctx(engine, clock, policy=BASE_POLICY, budget=BASE_BUDGET)
    client = _client(ctx)
    with client:
        before = _ws_call(client, "autonomy.status", {})
        assert before["payload"]["enabled"] is False
        monkeypatch.setenv("SORA_AUTONOMY_ENABLED", "1")
        monkeypatch.setenv("SORA_AUTONOMY_START_HOUR", "0")
        after = _ws_call(client, "autonomy.status", {})
        assert after["payload"]["enabled"] is False
        assert after["payload"]["policy"]["allowed_start_hour"] == 9


@pytest.mark.asyncio
async def test_configure_refuses_invalid_payloads(engine, clock) -> None:
    """Every bad value is a refusal, never a guess (fail-closed)."""

    ctx = _ctx(engine, clock, policy=BASE_POLICY, budget=BASE_BUDGET)
    client = _client(ctx)
    with client:
        for payload, fragment in (
            ({}, "boolean"),
            ({"enabled": "yes"}, "boolean"),
            ({"enabled": True, "allowed_start_hour": 8}, "pair"),
            ({"enabled": True, "allowed_start_hour": 24, "allowed_end_hour": 23}, "range"),
            ({"enabled": True, "allowed_start_hour": 9, "allowed_end_hour": 9}, "empty"),
            ({"enabled": True, "request_count": -1}, "negative"),
            ({"enabled": True, "input_tokens": "many"}, "integer"),
        ):
            reply = _ws_call(client, "autonomy.configure", payload)
            assert reply["type"] == "error", (payload, reply)
            assert reply["payload"]["code"] == "invalid_request", (payload, reply)
            assert fragment in reply["payload"]["message"], (payload, reply)
        # Nothing was recorded: the ledger only ever holds valid decisions.
        effective = await ctx.autonomy_config.effective(BASE_POLICY, BASE_BUDGET)
        assert effective.last_event is None


@pytest.mark.asyncio
async def test_status_survives_a_real_conversation_store(engine, clock) -> None:
    """The pending-tools read is an async COUNT. Called un-awaited it crashed
    autonomy.status with int(coroutine) -- and took the whole socket down --
    in any context that actually wired conversations. Every earlier test used
    a context without one, which is exactly how it stayed invisible."""

    from sora.application.conversation import ConversationStore

    conversations = ConversationStore(engine)
    ctx = _ctx(engine, clock, policy=BASE_POLICY, budget=BASE_BUDGET)
    ctx.conversations = conversations
    client = _client(ctx)
    with client:
        reply = _ws_call(client, "autonomy.status", {})
        assert reply["type"] == "autonomy.state", reply
        # The gates list carries the resolved count, not a crash.
        tools_gate = next(g for g in reply["payload"]["gates"] if g["gate"] == "pending_tools")
        assert tools_gate["passing"] is True


@pytest.mark.asyncio
async def test_configure_without_captured_policy_is_unavailable(engine, clock) -> None:
    """A context that never captured a policy has nothing to configure."""

    ctx = _ctx(engine, clock, policy=None, budget=None)
    client = _client(ctx)
    with client:
        reply = _ws_call(client, "autonomy.configure", {"enabled": True})
        assert reply["type"] == "error", reply
        assert reply["payload"]["code"] == "unavailable", reply


@pytest.mark.asyncio
async def test_enable_starts_heartbeat_exactly_once(engine, clock) -> None:
    """Enabling must start the tick loop; re-enabling must not start a second."""

    ctx = _ctx(engine, clock, policy=BASE_POLICY, budget=BASE_BUDGET)
    started: list[int] = []

    def _start() -> None:
        started.append(1)

    ctx.autonomy_start_heartbeat = _start
    ctx.autonomy_heartbeat_running = lambda: bool(started)

    envelope_on = Envelope(
        type="autonomy.configure", payload={"enabled": True, "allowed_start_hour": 9,
                                            "allowed_end_hour": 22}
    )
    first = await handle_command(ctx, envelope_on)
    assert first.type == "autonomy.state"
    assert started == [1]

    # Already enabled: no second start. Idempotence is what makes the hook
    # safe to call on every transition instead of carefully tracked.
    second = await handle_command(ctx, envelope_on)
    assert second.type == "autonomy.state"
    assert started == [1]

    envelope_off = Envelope(type="autonomy.configure", payload={"enabled": False})
    off = await handle_command(ctx, envelope_off)
    assert off.type == "autonomy.state"
    assert off.payload["enabled"] is False
    # A disable must not stop the producers: reminders are a different gate
    # than spending (design §14.6), and the policy now refuses new work anyway.
    assert ctx.autonomy_policy.enabled is False


# --- disable preempts the step in flight ----------------------------------


class GatedExecutor:
    """An executor that parks mid-run, i.e. a step in flight when the user
    turns the switch off. The gate is what makes the preemption observable:
    by the time the draft arrives, permission is already gone."""

    kind = "memory_curation"

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.calls = 0

    async def run(self, *, command: StepCommand, project: dict[str, Any]) -> str:
        self.calls += 1
        self.entered.set()
        await self.release.wait()
        return "一步迟到的草稿，不该成为事实。"


@pytest.mark.asyncio
async def test_disable_preempts_in_flight_step_and_keeps_cost(engine, clock) -> None:
    activity = ActivityStore(engine)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的短篇", owner="companion")
    executor = GatedExecutor()
    coordinator = StepCoordinator()
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id="config-runtime",
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(request_count=10, input_tokens=9_000, output_tokens=2_000),
        coordinator=coordinator,
    )
    service.register_executor(executor)
    ctx = CoreContext(
        token=TOKEN,
        data_dir=".",
        health_fn=lambda: asyncio.sleep(0, result=True),
        activity=activity,
        steps=service,
        step_coordinator=coordinator,
        autonomy_policy=AutonomyPolicy(enabled=True),
        autonomy_budget=BudgetLimits(request_count=10, input_tokens=9_000, output_tokens=2_000),
        autonomy_config=AutonomyConfigStore(engine, clock=clock),
    )

    command = StepCommand(
        project_id=str(project["project_id"]),
        activity_kind="memory_curation",
        actor="companion",
        trigger="autonomous",
        idempotency_key="in-flight-1",
        expected_project_revision=int(project["revision"]),
        input_refs=({"source_id": await citable_source(engine), "revision": 1},),
    )
    run_task = asyncio.create_task(service.execute(command))
    await asyncio.wait_for(executor.entered.wait(), timeout=2)

    disable = Envelope(type="autonomy.configure", payload={"enabled": False})
    reply = await handle_command(ctx, disable)
    assert reply.type == "autonomy.state"
    assert reply.payload["enabled"] is False
    executor.release.set()
    snapshot = await asyncio.wait_for(run_task, timeout=2)

    # Interrupted, not failed and not cancelled: the work may have been paid
    # for but must not become a fact, and the project stays active.
    assert snapshot.phase == "interrupted", snapshot
    assert snapshot.completed_artifact_id is None
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None and after["status"] == "active"

    # The cost stays held: a preempted paid call must not read as a refund.
    store = ActivityBudgetStore(engine, clock=clock)
    held = await store.snapshot(scope="autonomy")
    assert held["held"]["request_count"] == 1

    # And the ledger carries the stop as an event with its own row.
    effective = await ctx.autonomy_config.effective(BASE_POLICY, BASE_BUDGET)
    assert effective.last_event is not None and effective.last_event.enabled is False


@pytest.mark.asyncio
async def test_budget_change_refuses_next_step_but_keeps_holds(engine, clock) -> None:
    """Lowering a cap means "no new spending", never a refund."""
    activity = ActivityStore(engine)
    budget = ActivityBudgetStore(engine, clock=clock)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id="config-runtime",
        budget=budget,
        budget_limits=BudgetLimits(request_count=5, input_tokens=9_000, output_tokens=2_000),
        coordinator=StepCoordinator(),
    )
    # One attempt already settled one request: it stays charged no matter what
    # the cap becomes next.
    reserved = await budget.reserve(
        attempt_id="attempt-past",
        scope="autonomy",
        limits=BudgetLimits(request_count=5),
        units={"request_count": 1, "input_tokens": 0, "output_tokens": 0},
    )
    assert reserved.ok
    await budget.settle(
        attempt_id="attempt-past",
        usage=None,
        estimated={"request_count": 1, "input_tokens": 0, "output_tokens": 0},
    )

    service.update_budget_limits(BudgetLimits(request_count=1))
    assert service.budget_limits is not None and service.budget_limits.request_count == 1

    refused = await budget.reserve(
        attempt_id="attempt-future",
        scope="autonomy",
        limits=service.budget_limits,
        units={"request_count": 1, "input_tokens": 0, "output_tokens": 0},
    )
    assert not refused.ok
    assert refused.reason == "budget_exhausted"

    # Raising the cap admits the next step again, and the earlier charge is
    # still counted against it rather than having vanished.
    service.update_budget_limits(BudgetLimits(request_count=2))
    admitted = await budget.reserve(
        attempt_id="attempt-future",
        scope="autonomy",
        limits=service.budget_limits,
        units={"request_count": 1, "input_tokens": 0, "output_tokens": 0},
    )
    assert admitted.ok


@pytest.mark.asyncio
async def test_latest_step_read_serves_the_activity_card(engine, clock) -> None:
    """``project.step.list`` with ``latest`` is the display read behind the
    近况 card: newest-first and cursorless — deliberately the opposite of the
    catch-up mode, whose contract (oldest-first page plus watermark) is
    re-asserted at the end so a display convenience cannot quietly move the
    reconnect semantics under every client. Driven over the real transport so
    the handler's passthrough is pinned too.
    """

    activity = ActivityStore(engine)
    await activity.record_companion_consent("grant")
    projects = []
    for title in ("latest-a", "latest-b", "latest-c"):
        project = await activity.create_story(title=title, owner="companion")
        projects.append(project)
        clock.advance(minutes=1)
    ctx = _ctx(engine, clock, policy=BASE_POLICY, budget=BASE_BUDGET)
    client = _client(ctx)
    with client:
        for project, key in zip(projects, ("latest-k1", "latest-k2", "latest-k3"), strict=True):
            reply = _ws_call(
                client,
                "project.step.execute",
                {
                    "project_id": project["project_id"],
                    "activity_kind": "memory_curation",
                    "actor": "companion",
                    "trigger": "manual",
                    "idempotency_key": key,
                    "expected_project_revision": project["revision"],
                    "input_refs": [{"source_id": await citable_source(engine)}],
                },
            )
            assert reply["type"] == "project.step.state", reply
            clock.advance(minutes=1)
        listed = _ws_call(client, "project.step.list", {"latest": 2})
        assert listed["type"] == "project.step.list", listed
        assert listed["payload"]["has_more"] is False
        assert listed["payload"]["watermark"] is None
        assert len(listed["payload"]["steps"]) == 2
        assert listed["payload"]["steps"][0]["project_id"] == str(projects[-1]["project_id"])
        assert listed["payload"]["steps"][0]["phase"] == "succeeded"
        filtered = _ws_call(
            client,
            "project.step.list",
            {"latest": 5, "project_id": projects[0]["project_id"]},
        )
        assert [s["project_id"] for s in filtered["payload"]["steps"]] == [
            str(projects[0]["project_id"])
        ]
        catchup = _ws_call(client, "project.step.list", {"limit": 2})
        assert catchup["payload"]["has_more"] is True
        assert catchup["payload"]["watermark"]["ended_at"] is not None
        assert catchup["payload"]["steps"][0]["step_id"] != listed["payload"]["steps"][0]["step_id"]
