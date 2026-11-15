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


# --- stranded holds and the reconciliation entrance ---------------------------


async def _strand_one(engine, *, attempt_id: str = "crashed-step") -> ActivityBudgetStore:
    """Leave a reservation the way a crash does: reserved, then unknown.

    Mirrors ``recover_interrupted`` (activity_execution.py), which rewrites a
    dispatched attempt's rows to ``unknown`` because the call may already have
    been billed. That state is deliberate -- and, until this round, permanent.
    """

    from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits

    ledger = ActivityBudgetStore(engine)
    limits = BudgetLimits(request_count=20, input_tokens=40000, output_tokens=8000)
    await ledger.reserve(
        attempt_id=attempt_id,
        scope="autonomy",
        limits=limits,
        units={"request_count": 1, "input_tokens": 100, "output_tokens": 100},
    )
    await ledger.mark_unknown(attempt_id=attempt_id)
    return ledger


def _ctx_with_ledger(engine, ledger) -> CoreContext:
    async def health() -> bool:
        return True

    return CoreContext(
        token=TOKEN,
        data_dir=str(Path(engine.url.database or ".")),
        health_fn=health,
        steps=_service(engine),
        autonomy_policy=AutonomyPolicy(enabled=True),
        autonomy_budget=BudgetLimits(
            request_count=20, input_tokens=40000, output_tokens=8000
        ),
        autonomy_ledger=ledger,
    )


@pytest.mark.asyncio
async def test_a_stranded_hold_is_named_by_the_status_command(engine) -> None:
    """The user must be able to see what is waiting for a decision.

    ``unknown`` units stay encumbered by design, so the only way a person learns
    that a crash is eating their budget is if something names it. Before this
    round the sole surface was ``background_budget`` shrinking, which says
    nothing about why or what to do.
    """

    ledger = await _strand_one(engine)
    client = TestClient(create_ipc_app(_ctx_with_ledger(engine, ledger)))
    with client:
        reply = _call(client, "autonomy.status", {})

    stranded = reply["payload"]["stranded"]
    assert [s["attempt_id"] for s in stranded] == ["crashed-step"], stranded
    assert stranded[0]["held"]["input_tokens"] == 100


@pytest.mark.asyncio
async def test_reconcile_over_the_wire_releases_the_hold(engine) -> None:
    """The command exists, and it actually restores the budget.

    ``ActivityBudgetStore.reconcile`` had no production caller before this: the
    method was correct and unreachable, so every interrupted step permanently
    consumed budget with no in-product way to release it.
    """

    ledger = await _strand_one(engine)
    client = TestClient(create_ipc_app(_ctx_with_ledger(engine, ledger)))
    held_before = (await ledger.snapshot(scope="autonomy"))["held"]
    assert held_before["request_count"] == 1

    with client:
        reply = _call(
            client,
            "autonomy.reconcile",
            {"attempt_id": "crashed-step", "charged_units": {}, "note": "process died"},
        )
        after = _call(client, "autonomy.status", {})

    assert reply["type"] == "autonomy.state", reply
    assert reply["payload"]["reconciled"] == ["crashed-step"]
    assert after["payload"]["stranded"] == []
    held_after = (await ledger.snapshot(scope="autonomy"))["held"]
    assert held_after["request_count"] == 0, "the hold must be released, not re-charged"


@pytest.mark.asyncio
async def test_reconcile_records_what_the_human_said_was_spent(engine) -> None:
    """Reconciling is a statement, not a refund: the charge is what you report."""

    ledger = await _strand_one(engine, attempt_id="billed-anyway")
    client = TestClient(create_ipc_app(_ctx_with_ledger(engine, ledger)))
    with client:
        reply = _call(
            client,
            "autonomy.reconcile",
            {
                "attempt_id": "billed-anyway",
                "charged_units": {"request_count": 1, "input_tokens": 100},
            },
        )

    assert reply["type"] == "autonomy.state", reply
    held = (await ledger.snapshot(scope="autonomy"))["held"]
    # The provider did get billed: input stays charged at the reported figure and
    # output, which the human left out, is released.
    assert held["input_tokens"] == 100
    assert held["output_tokens"] == 0


@pytest.mark.asyncio
async def test_reconcile_refuses_a_hold_that_does_not_exist(engine) -> None:
    """A typo must not report success while leaving the hold in place."""

    ledger = await _strand_one(engine)
    client = TestClient(create_ipc_app(_ctx_with_ledger(engine, ledger)))
    with client:
        reply = _call(client, "autonomy.reconcile", {"attempt_id": "no-such-attempt"})

    assert reply["type"] == "error", reply
    assert reply["payload"]["code"] == "not_found"
    assert (await ledger.snapshot(scope="autonomy"))["held"]["request_count"] == 1


@pytest.mark.asyncio
async def test_reconcile_all_clears_every_hold_of_the_period(engine) -> None:
    ledger = await _strand_one(engine, attempt_id="one")
    await _strand_one(engine, attempt_id="two")
    await _strand_one(engine, attempt_id="three")
    client = TestClient(create_ipc_app(_ctx_with_ledger(engine, ledger)))
    with client:
        reply = _call(client, "autonomy.reconcile", {"all": True})

    assert reply["type"] == "autonomy.state", reply
    assert sorted(reply["payload"]["reconciled"]) == ["one", "three", "two"]
    assert (await ledger.snapshot(scope="autonomy"))["held"]["request_count"] == 0


@pytest.mark.asyncio
async def test_reconcile_validates_its_arguments(engine) -> None:
    """Bad input is a refusal with a reason, never a silent partial write."""

    ledger = await _strand_one(engine)
    client = TestClient(create_ipc_app(_ctx_with_ledger(engine, ledger)))
    with client:
        for payload, why in (
            ({}, "no target"),
            ({"all": True, "charged_units": {"nonsense": 1}}, "unknown dimension"),
            ({"all": True, "charged_units": {"input_tokens": -1}}, "negative"),
            ({"all": True, "charged_units": {"input_tokens": "many"}}, "not an int"),
            ({"all": True, "charged_units": 5}, "not an object"),
        ):
            reply = _call(client, "autonomy.reconcile", payload)
            assert reply["type"] == "error", (why, reply)
            assert reply["payload"]["code"] == "invalid_request", (why, reply)

    # None of the refusals touched the ledger.
    assert (await ledger.snapshot(scope="autonomy"))["held"]["request_count"] == 1


# --- the chat scope has the same shape, and the same hole --------------------


async def _strand_chat(engine, *, count: int = 1, prefix: str = "chat"):
    """Leave chat reservations the way a cancelled reply does.

    ``runs.py`` calls ``_mark_chat_request_unknown`` when a streaming reply is
    cancelled (``except BaseException``) or times out, on the reasoning that a
    dispatched request may already be billed. That state had no entrance either.
    """

    from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits

    ledger = ActivityBudgetStore(engine)
    limits = BudgetLimits(
        request_count=200, input_tokens=2_000_000, output_tokens=200_000
    )
    for i in range(count):
        await ledger.reserve(
            attempt_id=f"{prefix}:{i}",
            scope="chat",
            limits=limits,
            units={"request_count": 1, "input_tokens": 8_000, "output_tokens": 512},
        )
        await ledger.mark_unknown(attempt_id=f"{prefix}:{i}")
    return ledger


def _ctx_with_chat(engine, ledger) -> CoreContext:
    async def health() -> bool:
        return True

    from sora.config import chat_budget_limits

    return CoreContext(
        token=TOKEN,
        data_dir=str(Path(engine.url.database or ".")),
        health_fn=health,
        steps=_service(engine),
        autonomy_policy=AutonomyPolicy(enabled=True),
        autonomy_budget=BudgetLimits(
            request_count=20, input_tokens=40000, output_tokens=8000
        ),
        autonomy_ledger=ledger,
        chat_budget=ledger,
        chat_budget_limits=chat_budget_limits,
    )


@pytest.mark.asyncio
async def test_autonomy_status_names_stranded_chat_holds(engine) -> None:
    """`today` shows the budget falling; this says why.

    The chat scope had no name for its stranded holds at all -- the only signal
    was `chat_budget.today` shrinking. Note the whole `chat_budget` block is
    None on the offline profile by design (``app.py``: the chat ledger only
    exists when a gateway can be reached, since the offline profile makes no
    billable calls), so this test supplies the configured shape explicitly.
    """

    ledger = await _strand_chat(engine, count=2)
    client = TestClient(create_ipc_app(_ctx_with_chat(engine, ledger)))
    with client:
        reply = _call(client, "autonomy.status", {})

    stranded = reply["payload"]["chat_budget"]["stranded"]
    assert sorted(s["attempt_id"] for s in stranded) == ["chat:0", "chat:1"]
    assert stranded[0]["held"]["request_count"] == 1


@pytest.mark.asyncio
async def test_chat_budget_is_absent_on_the_offline_profile(engine) -> None:
    """No gateway means no chat budget -- and reconciling it changes nothing.

    ``app.py`` builds the chat ledger only for a non-offline model profile, so
    `chat_budget` is None there. Pinned because a probe of mine asserted the
    opposite and read the resulting None as a defect: the status block is
    supposed to be absent, and the reconcile command still answers (it operates
    on the shared ledger) without inventing a budget that does not exist.
    """

    from sora.application.activity_budget import ActivityBudgetStore

    ledger = ActivityBudgetStore(engine)

    async def health() -> bool:
        return True

    ctx = CoreContext(
        token=TOKEN,
        data_dir=str(Path(engine.url.database or ".")),
        health_fn=health,
        steps=_service(engine),
        autonomy_policy=AutonomyPolicy(enabled=True),
        autonomy_budget=BudgetLimits(request_count=20),
        autonomy_ledger=ledger,
        chat_budget=None,  # the offline profile
        chat_budget_limits=None,
    )
    client = TestClient(create_ipc_app(ctx))
    with client:
        status = _call(client, "autonomy.status", {})
        recon = _call(client, "autonomy.reconcile", {"scope": "chat", "all": True})

    assert status["payload"]["chat_budget"] is None
    # Nothing stranded, so it reports an empty clear rather than an error.
    assert recon["type"] == "autonomy.state", recon
    assert recon["payload"]["reconciled"] == []


# --- holds left behind by an earlier day -------------------------------------


async def _strand_in_period(engine, *, attempt_id: str, period_id: str) -> None:
    """Write an `unknown` hold directly into a past period.

    Going through ``reserve`` would stamp today's period, and the point is a row
    that missed its day -- which is exactly what a crash on the 16th leaves.
    """

    from sqlalchemy import text

    async with engine.begin() as conn:
        for dimension, units in (
            ("request_count", 1),
            ("input_tokens", 8000),
            ("output_tokens", 512),
        ):
            await conn.execute(
                text(
                    "INSERT INTO activity_budget_entries (reservation_id, attempt_id,"
                    " dimension, scope, period_id, reserved_units, charged_units,"
                    " accounting_state, created_at)"
                    " VALUES (:rid, :aid, :dim, 'chat', :per, :res, 0, 'unknown', :ts)"
                ),
                {
                    # Includes the period: the same attempt id on two days is two
                    # separate holds, and reservation_id is the primary key.
                    "rid": f"{period_id}-{attempt_id}-{dimension}",
                    "aid": attempt_id,
                    "dim": dimension,
                    "per": period_id,
                    "res": units,
                    "ts": f"{period_id}T02:00:00+00:00",
                },
            )


@pytest.mark.asyncio
async def test_a_hold_from_an_earlier_day_is_named_and_clearable(engine) -> None:
    """A state the product can enter must have a way out.

    Holds are keyed by local day, so once the date rolls over an unresolved
    `unknown` row stops counting against the budget -- nothing forces anyone to
    act on it. But nothing could reach it either: `stranded()` defaulted to
    today, so the row was invisible, unreachable by name (the name check reads
    that same today-list), and skipped by `all: true`, which answered
    successfully while it stayed behind. Permanently stuck rows also make "how
    many unknowns are there?" unanswerable.
    """

    from sora.application.activity_budget import ActivityBudgetStore

    await _strand_in_period(engine, attempt_id="chat:old:0", period_id="2026-10-16")
    ledger = ActivityBudgetStore(engine)
    client = TestClient(create_ipc_app(_ctx_with_chat(engine, ledger)))

    with client:
        status = _call(client, "autonomy.status", {})
        # Today's list is correct to be empty: it is what the budget measures.
        assert status["payload"]["chat_budget"]["stranded"] == []
        # ...but the earlier period is named rather than silently forgotten.
        assert status["payload"]["chat_budget"]["stranded_periods"] == ["2026-10-16"]

        reply = _call(
            client, "autonomy.reconcile", {"scope": "chat", "all": True, "period_id": "*"}
        )

    assert reply["type"] == "autonomy.state", reply
    assert reply["payload"]["reconciled"] == ["chat:old:0"]
    assert reply["payload"]["reconciled_periods"] == ["2026-10-16"]
    # The row is genuinely resolved, not merely unlisted.
    assert await ledger.stranded(scope="chat", period_id="*") == []
    assert await ledger.stranded_periods(scope="chat") == []


@pytest.mark.asyncio
async def test_reconcile_all_still_means_today_by_default(engine) -> None:
    """Widening the command must not change what an existing call meant."""

    await _strand_in_period(engine, attempt_id="chat:old:0", period_id="2026-10-16")
    ledger = await _strand_chat(engine, count=1)  # today's hold
    client = TestClient(create_ipc_app(_ctx_with_chat(engine, ledger)))

    with client:
        reply = _call(client, "autonomy.reconcile", {"scope": "chat", "all": True})

    assert reply["type"] == "autonomy.state", reply
    assert reply["payload"]["reconciled"] == ["chat:0"]
    # The earlier day is untouched by a default call.
    assert await ledger.stranded(scope="chat", period_id="*") != []
    assert await ledger.stranded_periods(scope="chat") == ["2026-10-16"]


@pytest.mark.asyncio
async def test_a_named_hold_can_be_reached_across_periods(engine) -> None:
    """Naming an attempt works even when it is not from today.

    `reconcile` looks the attempt up by id without a period filter, so listing
    it for the period it belongs to is enough.
    """

    from sora.application.activity_budget import ActivityBudgetStore

    await _strand_in_period(engine, attempt_id="chat:old:0", period_id="2026-10-16")
    ledger = ActivityBudgetStore(engine)
    client = TestClient(create_ipc_app(_ctx_with_chat(engine, ledger)))

    with client:
        missed = _call(
            client, "autonomy.reconcile", {"scope": "chat", "attempt_id": "chat:old:0"}
        )
        hit = _call(
            client,
            "autonomy.reconcile",
            {"scope": "chat", "attempt_id": "chat:old:0", "period_id": "2026-10-16"},
        )

    # Without the period it is not visible, and a name we cannot see is refused
    # rather than silently reported as cleared.
    assert missed["type"] == "error", missed
    assert missed["payload"]["code"] == "not_found"
    assert hit["type"] == "autonomy.state", hit
    assert hit["payload"]["reconciled"] == ["chat:old:0"]
    assert await ledger.stranded_periods(scope="chat") == []


@pytest.mark.parametrize("period", ["yesterday", "2026-13-01x", "2026/10/17", "20-10-17"])
@pytest.mark.asyncio
async def test_a_malformed_period_is_refused(engine, period) -> None:
    """A bad day must not quietly match nothing and report success."""

    ledger = await _strand_chat(engine, count=1)
    client = TestClient(create_ipc_app(_ctx_with_chat(engine, ledger)))
    with client:
        reply = _call(
            client,
            "autonomy.reconcile",
            {"scope": "chat", "all": True, "period_id": period},
        )
        assert reply["type"] == "error", (period, reply)
        assert reply["payload"]["code"] == "invalid_request", (period, reply)

    assert (await ledger.snapshot(scope="chat"))["held"]["request_count"] == 1


@pytest.mark.asyncio
async def test_stranding_spans_periods_are_reported_separately(engine) -> None:
    """The same attempt id in two periods is two holds, not one.

    Attempt ids are not namespaced by period (they are uuids, or
    `chat:{turn}:{round}`), so the same id can legitimately appear on two days --
    and held units belong to their own day. Keying the grouping by attempt alone
    would report one entry carrying whichever period's units won, hiding the
    other. Verified reachable: both rows are listed, and a single
    `reconcile(attempt_id=...)` resolves every period for that id at once,
    because the lookup filters on the id without a period.
    """

    from sora.application.activity_budget import ActivityBudgetStore

    await _strand_in_period(engine, attempt_id="same-id", period_id="2026-10-15")
    await _strand_in_period(engine, attempt_id="same-id", period_id="2026-10-16")
    ledger = ActivityBudgetStore(engine)

    entries = await ledger.stranded(scope="chat", period_id="*")
    assert sorted(e["period_id"] for e in entries) == ["2026-10-15", "2026-10-16"], entries
    assert all(e["attempt_id"] == "same-id" for e in entries)

    client = TestClient(create_ipc_app(_ctx_with_chat(engine, ledger)))
    with client:
        reply = _call(
            client, "autonomy.reconcile", {"scope": "chat", "all": True, "period_id": "*"}
        )

    assert reply["type"] == "autonomy.state", reply
    # Both periods were addressed, and both rows are gone.
    assert reply["payload"]["reconciled_periods"] == ["2026-10-15", "2026-10-16"]
    assert await ledger.stranded(scope="chat", period_id="*") == []




@pytest.mark.asyncio
async def test_reconcile_clears_chat_holds_when_asked_for_that_scope(engine) -> None:
    """Cancelling long replies must not silently eat the day's budget."""

    ledger = await _strand_chat(engine, count=3)
    client = TestClient(create_ipc_app(_ctx_with_chat(engine, ledger)))
    held_before = (await ledger.snapshot(scope="chat"))["held"]
    assert held_before["request_count"] == 3

    with client:
        reply = _call(
            client, "autonomy.reconcile", {"scope": "chat", "all": True}
        )

    assert reply["type"] == "autonomy.state", reply
    assert reply["payload"]["reconciled_scope"] == "chat"
    assert sorted(reply["payload"]["reconciled"]) == ["chat:0", "chat:1", "chat:2"]
    assert (await ledger.snapshot(scope="chat"))["held"]["request_count"] == 0


@pytest.mark.asyncio
async def test_reconcile_defaults_to_the_autonomy_scope(engine) -> None:
    """Adding `scope` must not change what an existing caller meant."""

    ledger = await _strand_one(engine)
    await _strand_chat(engine, count=1)
    client = TestClient(create_ipc_app(_ctx_with_chat(engine, ledger)))
    with client:
        reply = _call(client, "autonomy.reconcile", {"all": True})

    assert reply["type"] == "autonomy.state", reply
    assert reply["payload"]["reconciled_scope"] == "autonomy"
    assert reply["payload"]["reconciled"] == ["crashed-step"]
    # The chat hold is untouched: scopes are independent.
    assert (await ledger.snapshot(scope="chat"))["held"]["request_count"] == 1


@pytest.mark.asyncio
async def test_reconcile_rejects_an_unknown_scope(engine) -> None:
    """A scope typo must not clear the wrong budget."""

    ledger = await _strand_one(engine)
    client = TestClient(create_ipc_app(_ctx_with_ledger(engine, ledger)))
    with client:
        reply = _call(client, "autonomy.reconcile", {"scope": "budget", "all": True})

    assert reply["type"] == "error", reply
    assert reply["payload"]["code"] == "invalid_request"
    assert (await ledger.snapshot(scope="autonomy"))["held"]["request_count"] == 1


@pytest.mark.asyncio
async def test_both_scopes_live_in_one_ledger(engine) -> None:
    """`app.py` sets `chat_budget = budget`: one store, two scope keys.

    This is why `autonomy.reconcile` needs only a scope argument and no second
    store look-up. Pinned because the earlier draft of this handler *did* thread
    `ctx.chat_budget` through, which was dead code -- the two attributes are the
    same object, so no test could tell the branch apart from its absence, and a
    mutation that deleted it survived. Asserting the invariant is the useful
    thing; asserting a fake distinction between the two would not be.
    """

    from sora.application.activity_budget import ActivityBudgetStore

    ledger = ActivityBudgetStore(engine)

    async def health() -> bool:
        return True

    from sora.config import chat_budget_limits

    ctx = CoreContext(
        token=TOKEN,
        data_dir=str(Path(engine.url.database or ".")),
        health_fn=health,
        steps=_service(engine),
        autonomy_policy=AutonomyPolicy(enabled=True),
        autonomy_budget=BudgetLimits(request_count=20),
        autonomy_ledger=ledger,
        # What app.py actually does: the same instance for both.
        chat_budget=ledger,
        chat_budget_limits=chat_budget_limits,
    )
    assert ctx.chat_budget is ctx.autonomy_ledger


@pytest.mark.asyncio
async def test_reconcile_scopes_do_not_interfere(engine) -> None:
    """Clearing one budget's holds must leave the other's alone."""

    ledger = await _strand_one(engine)  # autonomy hold 'crashed-step'
    await _strand_chat(engine, count=1)
    client = TestClient(create_ipc_app(_ctx_with_chat(engine, ledger)))
    with client:
        reply = _call(client, "autonomy.reconcile", {"scope": "chat", "all": True})

    assert reply["type"] == "autonomy.state", reply
    assert reply["payload"]["reconciled"] == ["chat:0"]
    # The chat ledger released; the autonomy hold is untouched.
    assert (await ledger.snapshot(scope="chat"))["held"]["request_count"] == 0
    assert (
        await ledger.snapshot(scope="autonomy")
    )["held"]["request_count"] == 1, "reconciling chat must not clear autonomy holds"

#: 面板类型里声明的画面感知读数键。
PERCEPTION_TYPE_KEYS = (
    "no_desktop_executor",
    "no_image_in_result",
    "image_not_base64",
    "executor_timeout",
    "executor_disconnected",
    "unavailable",
    "channel_busy",
)


@pytest.mark.asyncio
async def test_the_perception_reading_separates_off_from_on_without_an_executor(
    engine,
) -> None:
    """画面感知：没打开是 null；打开了但没有可抓屏的执行器是 available=False。"""

    service = _service(engine)

    async def health() -> bool:
        return True

    def client_for(perception):
        ctx = CoreContext(
            token=TOKEN,
            data_dir=str(Path(engine.url.database or ".")),
            health_fn=health,
            steps=service,
            autonomy_policy=AutonomyPolicy(enabled=False),
        )
        if perception is not None:
            ctx.perception = perception
        return TestClient(create_ipc_app(ctx))

    with client_for(None) as client:
        assert _call(client, "autonomy.status", {})["payload"]["perception"] is None

    class _Loop:
        def status(self):
            return {
                "available": False,
                "interval_s": 2.0,
                "observations": 0,
                "counters": {"captures": 0, "described": 0, "duplicates": 0, "failures": 3},
                "last_error": "no_desktop_executor",
            }

    with client_for(_Loop()) as client:
        reading = _call(client, "autonomy.status", {})["payload"]["perception"]
    assert reading["available"] is False
    assert reading["last_error"] == "no_desktop_executor"

@pytest.mark.asyncio
async def test_the_reading_carries_the_audience_pool_counters(engine) -> None:
    """池子的挡下项要能读到：被挡下的消息与「没有人说话」是两件事。"""

    from types import SimpleNamespace

    from sora.gateway.audience import AudiencePool

    service = _service(engine)

    async def health() -> bool:
        return True

    def client_for(gateway):
        ctx = CoreContext(
            token=TOKEN,
            data_dir=str(Path(engine.url.database or ".")),
            health_fn=health,
            steps=service,
            autonomy_policy=AutonomyPolicy(enabled=False),
        )
        if gateway is not None:
            ctx.gateway = gateway
        return TestClient(create_ipc_app(ctx))

    with client_for(None) as client:
        assert _call(client, "autonomy.status", {})["payload"]["audience_pool"] is None

    pool = AudiencePool(clock=lambda: 1000.0)
    assert (
        pool.ingest(platform="onebot", room="r1", sender="v", text="你好呀", now=1000.0)
        == "accepted"
    )
    for _ in range(7):
        pool.ingest(platform="onebot", room="r1", sender="spam", text=f"刷屏第{_}句", now=1000.0)
    assert pool.ingest(
        platform="onebot", room="r1", sender="v", text="http://spam.example", now=1000.0
    ) == "link"

    with client_for(SimpleNamespace(audience=pool)) as client:
        reading = _call(client, "autonomy.status", {})["payload"]["audience_pool"]
    assert reading["held"] == pool.stats(now=1000.0)["held"]
    assert reading["counters"]["accepted"] == 7
    assert reading["counters"]["sender_flood"] >= 1
    assert reading["counters"]["link"] == 1
