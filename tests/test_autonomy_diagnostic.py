""""She never does anything by herself" has to be an answerable question.

The autonomy switch and its budget are environment variables, read once at
startup, and the heartbeat swallows each tick's outcome. So the most common
complaint about this feature had no answer: the only way to find out why she is
not acting was to read the source.

`autonomy.status` closes that. The properties worth protecting:

- **Every gate is reported, not just the failing one.** A payload naming only
  the blocker cannot distinguish "one thing is wrong" from "everything is".
- **The first unmet gate is named separately.** Fixing the others changes
  nothing until that one is fixed, so reporting a flat list would still leave
  the user guessing about order.
- **Configured is not the same as acting.** A fully green gate list with no
  executors registered is still "she will never do anything", and that is the
  configuration this ships in by default.
- **"Has not ticked yet" is not "declined".** A brand new Core has not decided
  anything, and conflating the two would send someone hunting a bug.
- **The reason vocabulary is single-sourced** with the tick itself, so the
  diagnostic cannot report reasons the code never produces.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from starlette.testclient import TestClient

from sora.application.activity import ActivityStore
from sora.application.activity_autonomy import (
    ACTIONABLE_REASONS,
    DECLINE_REASONS,
    AutonomyPolicy,
    diagnose,
    work_is_pending,
)
from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import ActivityStepService, LocalCurationExecutor
from sora.ipc import CoreContext, create_ipc_app
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine


async def citable_source(engine) -> str:
    """一条真实存在的证据行。步边界现在会核它（审计 F-4）。"""

    from sora.cognition.store import CognitionStore

    return await CognitionStore(engine).append_evidence(
        content="测试用的可引用来源", source="test"
    )

TOKEN = "diag-token"
# 06:00 UTC is 14:00 at UTC+8, inside the default allowed window. The allowed
# hours are local wall clock, so a UTC-shaped test timestamp can silently land
# outside them -- the same trap the share-chain test hit.
BASE = datetime(2026, 10, 4, 6, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "diag.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


def _service(engine) -> ActivityStepService:
    return ActivityStepService(
        engine,
        activity=ActivityStore(engine),
        clock=FakeClock(BASE),
        runtime_instance_id="diag-runtime",
        budget=ActivityBudgetStore(engine, clock=FakeClock(BASE)),
        budget_limits=BudgetLimits(request_count=10, input_tokens=1000, output_tokens=1000),
    )


# --- the function ------------------------------------------------------------


@pytest.mark.asyncio
async def test_all_gates_are_listed_with_their_state(engine) -> None:
    service = _service(engine)
    status = diagnose(
        now=BASE,
        policy=AutonomyPolicy(enabled=False),
        steps=service,
        vault_open=False,
        busy=True,
        pending_tools=2,
        consent_granted=False,
    )
    gates = {g["gate"]: g["passing"] for g in status["gates"]}
    assert set(gates) >= {
        "disabled",
        "outside_allowed_hours",
        "vault_sealed",
        "busy",
        "pending_tools",
        "consent_required",
        "no_executor",
    }
    assert gates["disabled"] is False
    assert gates["vault_sealed"] is False
    assert gates["busy"] is False
    assert gates["pending_tools"] is False
    assert gates["consent_required"] is False
    # Enabled is the first gate, so it is the one to fix first even though
    # several others are also unmet.
    assert status["blocked_by"] == "disabled"
    assert len(status["blocked_by_all"]) >= 5


@pytest.mark.asyncio
async def test_the_zero_provider_default_can_still_do_something(engine) -> None:
    """With no Provider the local curation kind is registered, and that is the point.

    An earlier version of this test assumed an empty registry and asserted
    "no_executor". That assumption was wrong: the local kind is always
    available, which is what makes the shipped default useful rather than inert.
    """

    service = _service(engine)
    assert service.available_kinds() == ("memory_curation",)
    status = diagnose(
        now=BASE,
        policy=AutonomyPolicy(enabled=True, allowed_start_hour=0, allowed_end_hour=23),
        steps=service,
        vault_open=True,
    )
    assert status["available_kinds"] == ["memory_curation"]
    assert status["blocked_by"] is None, "默认装配不该被自己判为不可用"


@pytest.mark.asyncio
async def test_a_service_with_no_executor_says_so(engine) -> None:
    """A registry with nothing in it is a real state and must be named.

    Reached by clearing the registry rather than by relying on construction
    defaults, because the local kind is normally present.
    """

    service = _service(engine)
    service._executors.clear()  # noqa: SLF001 - constructing this state on purpose
    status = diagnose(
        now=BASE,
        policy=AutonomyPolicy(enabled=True, allowed_start_hour=0, allowed_end_hour=23),
        steps=service,
        vault_open=True,
    )
    assert status["enabled"] is True, "开关是开的"
    assert status["available_kinds"] == []
    assert status["blocked_by"] == "no_executor", (
        "配置正确但没有可执行器，与'没配置'是两回事，必须能分开"
    )


@pytest.mark.asyncio
async def test_a_configured_service_with_an_executor_reports_nothing_blocking(
    engine,
) -> None:
    service = _service(engine)
    service.register_executor(LocalCurationExecutor())
    status = diagnose(
        now=BASE,
        policy=AutonomyPolicy(enabled=True, allowed_start_hour=0, allowed_end_hour=23),
        steps=service,
        vault_open=True,
    )
    assert status["blocked_by"] is None, status
    assert status["available_kinds"] == ["memory_curation"]


@pytest.mark.asyncio
async def test_outside_the_window_is_named_as_such(engine) -> None:
    service = _service(engine)
    service.register_executor(LocalCurationExecutor())
    # 03:00 local is outside a 9-22 window.
    status = diagnose(
        now=datetime(2026, 10, 4, 19, 0, tzinfo=UTC),  # 03:00 at UTC+8
        policy=AutonomyPolicy(enabled=True, allowed_start_hour=9, allowed_end_hour=22),
        steps=service,
        vault_open=True,
    )
    assert status["blocked_by"] == "outside_allowed_hours"


@pytest.mark.asyncio
async def test_a_fresh_process_has_not_declined_anything_yet(engine) -> None:
    """None is a real answer and must not be dressed up as a reason."""

    service = _service(engine)
    status = diagnose(
        now=BASE, policy=AutonomyPolicy(enabled=True), steps=service, vault_open=True
    )
    assert status["last_reason"] is None
    assert status["actionable"] == []


@pytest.mark.asyncio
async def test_a_momentary_reason_is_not_marked_actionable(engine) -> None:
    """`busy` is a fact about the last second, not a setting to change."""

    service = _service(engine)
    status = diagnose(
        now=BASE,
        policy=AutonomyPolicy(enabled=True),
        steps=service,
        vault_open=True,
        last_reason="busy",
    )
    assert status["last_reason"] == "busy"
    assert status["actionable"] == [], "busy 不该被当成可操作项"
    status = diagnose(
        now=BASE,
        policy=AutonomyPolicy(enabled=True),
        steps=service,
        vault_open=True,
        last_reason="disabled",
    )
    assert status["actionable"] == ["disabled"], "disabled 是可操作的"


def test_the_reason_vocabulary_matches_what_the_tick_can_produce() -> None:
    """A reason the tick never emits would be a promise the code keeps."""

    # Spot-check against the strings the tick actually returns.
    emitted = {
        "disabled",
        "outside_allowed_hours",
        "vault_sealed",
        "busy",
        "pending_tools",
        "consent_required",
        "no_candidate",
        "arbiter_denied",
        "project_not_active",
        "budget_exhausted",
        "executed",
    }
    assert emitted <= set(DECLINE_REASONS)
    assert set(DECLINE_REASONS) - emitted == {"no_executor"}, (
        "no_executor 是配置层的原因，tick 只在选不出执行器时才走到"
    )
    assert ACTIONABLE_REASONS <= set(DECLINE_REASONS)


# --- over the wire -----------------------------------------------------------


def _call(client: TestClient, type_: str, payload: dict) -> dict:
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
            {"v": 1, "id": str(uuid4()), "revision": 0, "type": type_, "payload": payload}
        )
        return ws.receive_json()


@pytest.mark.asyncio
async def test_the_command_answers_with_the_budget_and_the_policy(engine) -> None:
    """Reachable over the real transport, and complete enough to act on."""

    service = _service(engine)
    service.register_executor(LocalCurationExecutor())

    async def health() -> bool:
        return True

    ctx = CoreContext(
        token=TOKEN,
        data_dir=str(Path(engine.url.database or ".")),
        health_fn=health,
        steps=service,
        autonomy_policy=AutonomyPolicy(enabled=True),
        autonomy_budget=BudgetLimits(
            request_count=10, input_tokens=1000, output_tokens=1000
        ),
    )
    ctx.autonomy_last_reason = "no_candidate"
    client = TestClient(create_ipc_app(ctx))
    with client:
        reply = _call(client, "autonomy.status", {})

    assert reply["type"] == "autonomy.state", reply
    payload = reply["payload"]
    assert "enabled" in payload
    assert payload["policy"]["max_steps_per_tick"] == 1
    assert payload["budget"] == {
        "request_count": 10,
        "input_tokens": 1000,
        "output_tokens": 1000,
    }
    assert payload["last_reason"] == "no_candidate"
    assert payload["available_kinds"] == ["memory_curation"]


@pytest.mark.asyncio
async def test_the_command_answers_even_when_autonomy_is_off(engine) -> None:
    """The most important time to be able to ask is when it is switched off."""

    service = _service(engine)

    async def health() -> bool:
        return True

    client = TestClient(
        create_ipc_app(
            CoreContext(
                token=TOKEN,
                data_dir=str(Path(engine.url.database or ".")),
                health_fn=health,
                steps=service,
                autonomy_policy=AutonomyPolicy(enabled=False),
            )
        )
    )
    with client:
        reply = _call(client, "autonomy.status", {})
    assert reply["type"] == "autonomy.state"
    # Off is stated plainly rather than the field being omitted.
    assert reply["payload"]["enabled"] is False
    assert reply["payload"]["blocked_by"] == "disabled"


@pytest.mark.asyncio
async def test_a_missing_step_runtime_says_unavailable(engine) -> None:
    """Same "not equipped" answer as every other step command."""

    async def health() -> bool:
        return True

    client = TestClient(
        create_ipc_app(
            CoreContext(
                token=TOKEN, data_dir=str(Path(engine.url.database or ".")), health_fn=health
            )
        )
    )
    with client:
        reply = _call(client, "autonomy.status", {})
    assert reply["type"] == "error"
    assert reply["payload"]["code"] == "unavailable"


@pytest.mark.asyncio
async def test_a_context_with_no_captured_policy_refuses_rather_than_guesses(
    engine,
) -> None:
    """Reporting a re-read of the environment would be a guess, not an observation.

    The heartbeat holds the policy object it was built with, so a context that
    never captured one has no running autonomy to describe.
    """

    service = _service(engine)
    service.register_executor(LocalCurationExecutor())

    async def health() -> bool:
        return True

    client = TestClient(
        create_ipc_app(
            CoreContext(
                token=TOKEN,
                data_dir=str(Path(engine.url.database or ".")),
                health_fn=health,
                steps=service,
            )
        )
    )
    with client:
        reply = _call(client, "autonomy.status", {})
    assert reply["type"] == "error"
    assert "not captured" in reply["payload"]["message"]


@pytest.mark.asyncio
async def test_the_diagnostic_reports_the_running_policy_not_the_environment(
    engine, monkeypatch
) -> None:
    """The bug this file's last round shipped: a diagnostic that follows the env.

    An earlier version called ``autonomy_policy_from_env()`` per request while the
    heartbeat held the object captured at startup. Editing the environment after
    start therefore changed the answer without changing anything that was
    actually running -- a diagnostic confidently reporting a policy nobody used.
    """

    from sora.application.activity_autonomy import AutonomyPolicy as Policy
    from sora.application.activity_budget import BudgetLimits

    service = _service(engine)
    service.register_executor(LocalCurationExecutor())

    async def health() -> bool:
        return True

    ctx = CoreContext(
        token=TOKEN,
        data_dir=str(Path(engine.url.database or ".")),
        health_fn=health,
        steps=service,
    )
    # What was in force when the process started.
    ctx.autonomy_policy = Policy(enabled=True, allowed_start_hour=6, allowed_end_hour=7)
    ctx.autonomy_budget = BudgetLimits(
        request_count=11, input_tokens=2222, output_tokens=3333
    )

    # The environment now says something quite different.
    monkeypatch.setenv("SORA_AUTONOMY_ENABLED", "0")
    monkeypatch.setenv("SORA_AUTONOMY_START_HOUR", "23")
    monkeypatch.setenv("SORA_AUTONOMY_END_HOUR", "23")

    client = TestClient(create_ipc_app(ctx))
    with client:
        reply = _call(client, "autonomy.status", {})
    payload = reply["payload"]
    assert payload["enabled"] is True, "环境改了，但生效的配置没改"
    assert payload["policy"]["allowed_start_hour"] == 6
    assert payload["policy"]["allowed_end_hour"] == 7
    assert payload["budget"] == {
        "request_count": 11,
        "input_tokens": 2222,
        "output_tokens": 3333,
    }


def test_the_diagnostic_never_raises_on_a_momentary_condition(engine) -> None:
    """It is called from a shell, so it must not be able to take Core down."""

    service = _service(engine)
    for last in DECLINE_REASONS:
        status = diagnose(
            now=BASE + timedelta(minutes=7),
            policy=AutonomyPolicy(enabled=True),
            steps=service,
            vault_open=True,
            last_reason=last,
        )
        assert status["last_reason"] == last
        assert isinstance(status["gates"], list)


# --- the work gate: configuration is not opportunity ------------------------


@pytest.mark.asyncio
async def test_a_fully_configured_core_with_an_empty_queue_says_there_is_no_work(
    engine,
) -> None:
    """The state this whole command exists for, and the one I had missed.

    Every configuration gate green plus an empty queue is indistinguishable,
    to a user, from a feature that is broken. Reporting "all clear" there is
    the failure this function was written to remove.
    """

    from sora.application.life import InitiativeStore

    initiatives = InitiativeStore(engine, clock=FakeClock(BASE))
    service = _service(engine)
    service.register_executor(LocalCurationExecutor())
    assert await work_is_pending(initiatives) is False, "队列为空"

    status = diagnose(
        now=BASE,
        policy=AutonomyPolicy(enabled=True, allowed_start_hour=0, allowed_end_hour=23),
        steps=service,
        work_pending=await work_is_pending(initiatives),
        vault_open=True,
    )
    # Everything is configured...
    assert status["enabled"] is True
    assert status["available_kinds"] == ["memory_curation"]
    # ...and the answer is still "there is nothing to do", not "all clear".
    assert status["blocked_by"] == "no_work_pending"
    assert "no_work_pending" in status["blocked_by_all"]


@pytest.mark.asyncio
async def test_a_pending_candidate_clears_the_work_gate(engine) -> None:
    from sora.application.life import InitiativeStore

    initiatives = InitiativeStore(engine, clock=FakeClock(BASE))
    await initiatives.propose(
        kind="intention_due",
        reason="test",
        payload={"note": "该回信了"},
        source_evidence_id="evidence-1",
        now=BASE,
    )
    assert await work_is_pending(initiatives) is True

    service = _service(engine)
    service.register_executor(LocalCurationExecutor())
    status = diagnose(
        now=BASE,
        policy=AutonomyPolicy(enabled=True, allowed_start_hour=0, allowed_end_hour=23),
        steps=service,
        work_pending=True,
        vault_open=True,
    )
    assert status["blocked_by"] is None, status["blocked_by_all"]


@pytest.mark.asyncio
async def test_an_unknown_work_state_is_unknown_not_false() -> None:
    """A store that cannot answer must not be read as "there is no work"."""

    assert await work_is_pending(None) is None

    class BrokenStore:
        async def list_proposed(self, limit: int = 10):  # type: ignore[no-untyped-def]
            raise RuntimeError("database is locked")

    assert await work_is_pending(BrokenStore()) is None

    service = _service(engine)
    service.register_executor(LocalCurationExecutor())
    status = diagnose(
        now=BASE,
        policy=AutonomyPolicy(enabled=True, allowed_start_hour=0, allowed_end_hour=23),
        steps=service,
        work_pending=await work_is_pending(BrokenStore()),
        vault_open=True,
    )
    gate = next(g for g in status["gates"] if g["gate"] == "no_work_pending")
    assert gate["passing"] is None, "查不到不等于没有"
    assert gate["unknown"] is True
    # Unknown must not masquerade as a blocker.
    assert "no_work_pending" not in status["blocked_by_all"]


def test_diagnose_stays_pure_and_never_touches_a_store(engine) -> None:
    """A helper whose job is to explain the world should not do I/O."""

    service = _service(engine)
    service.register_executor(LocalCurationExecutor())
    # No event loop, no store, no await: the call returns a value directly.
    result = diagnose(
        now=BASE,
        policy=AutonomyPolicy(enabled=True),
        steps=service,
        work_pending=None,
    )
    assert isinstance(result, dict)
    assert result["last_reason"] is None


def test_the_gate_order_is_advice_not_a_mirror_of_the_tick(engine) -> None:
    """The one place the fix-first order deliberately differs from the tick.

    The tick checks for a candidate, then for an executor, and collapses
    "nothing I can run" into ``no_candidate`` -- so it never reports
    ``no_executor`` at all. The diagnostic puts ``no_work_pending`` ahead of
    ``no_executor`` on purpose: with an empty queue, installing an executor
    changes nothing, so telling the user to do that first would be advice that
    does not help.

    Pinned so the divergence reads as a decision rather than drift.
    """

    service = _service(engine)
    service._executors.clear()  # noqa: SLF001 - no executor on purpose
    status = diagnose(
        now=BASE,
        policy=AutonomyPolicy(enabled=True, allowed_start_hour=0, allowed_end_hour=23),
        steps=service,
        work_pending=False,
        vault_open=True,
    )
    order = [g["gate"] for g in status["gates"]]
    assert order.index("no_work_pending") < order.index("no_executor")
    assert status["blocked_by"] == "no_work_pending"
    # Both are genuinely unmet; only the advice is ordered.
    assert set(status["blocked_by_all"]) == {"no_work_pending", "no_executor"}
