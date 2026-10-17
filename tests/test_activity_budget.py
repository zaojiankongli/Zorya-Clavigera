"""B4 R2: the paid path has to be unable to lie about money.

R1 proved a step is durable and idempotent. R2 adds the part that can actually
cost something, so the tests here attack the accounting rather than the
plumbing:

- A reservation is all-dimensions or nothing: a step that can afford output
  tokens but not request count must not exist (design §7, RT-04).
- An unreported usage charges the FULL reservation. Writing 0 for a call that
  was billed is the one error that silently refunds real money.
- ``unknown`` is not ``released``: a dispatched attempt whose outcome we cannot
  see keeps holding its units, so daily budgets cannot refill by accumulating
  uncertainty (RT-11).
- Release is reachable only before dispatch. That distinction is the whole
  reason the two states exist.
- Zero Provider means zero outbound requests, verified by counting transport
  calls rather than by trusting a flag (RT-13).
- An adapter that does not declare limit support is refused before dispatch,
  never silently trusted (RT-15).

The model is a scripted double throughout. No test here spends money or needs
a network, which is also how we know the zero-Provider claim is structural.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.activity import ActivityStore
from sora.application.activity_budget import (
    ActivityBudgetStore,
    BudgetLimits,
    period_id_for,
)
from sora.application.activity_execution import (
    ActivityStepService,
    StepCommand,
    StepError,
)
from sora.application.activity_model_step import (
    ControlledCallPolicy,
    ModelStepExecutor,
)
from sora.config import autonomy_budget_limits
from sora.ports.clock import FakeClock
from sora.ports.model import (
    ModelAdapterCapabilities,
    ModelChunk,
    ModelProviderError,
    ModelRequestLimits,
    ModelUsage,
)
from sora.store import apply_migrations, create_engine, dispose_engine


async def citable_source(engine) -> str:
    """一条真实存在的证据行。步边界现在会核它（审计 F-4）。"""

    from sora.cognition.store import CognitionStore

    return await CognitionStore(engine).append_evidence(
        content="测试用的可引用来源", source="test"
    )

RUNTIME_ID = "runtime-r2"
NOW = datetime(2026, 10, 3, 10, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "budget.db")
    applied = await apply_migrations(engine)
    assert "0032_activity_step_runtime" in applied
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


@pytest_asyncio.fixture
async def budget(engine, clock):
    return ActivityBudgetStore(engine, clock=clock)


class ScriptedModel:
    """A model double that records how it was called.

    ``capabilities`` is settable so a test can present an adapter that claims
    nothing, which is what the refusal path must reject.
    """

    def __init__(
        self,
        *,
        text: str = "她把窗台上的薄荷浇了半杯水。",
        usage: ModelUsage | None = None,
        capabilities: ModelAdapterCapabilities | None = None,
        fail: bool = False,
    ) -> None:
        self.profile_id = "scripted"
        self.supports_tools = False
        self._text = text
        self._usage = usage
        self._fail = fail
        self.capabilities = capabilities or ModelAdapterCapabilities(
            supports_request_limits=True, reports_usage=True
        )
        # Proof of what crossed the wire, rather than a claim that it didn't.
        self.calls: list[dict] = []

    async def stream(
        self,
        *,
        system: str,
        history: list[dict],
        user_text: str,
        tools: list[dict] | None = None,
        limits: ModelRequestLimits | None = None,
    ):
        self.calls.append(
            {
                "system": system,
                "user_text": user_text,
                "tools": tools,
                "limits": limits,
            }
        )
        if self._fail:
            raise ModelProviderError("timeout")
        yield ModelChunk(text=self._text, done=False)
        yield ModelChunk(text="", done=True, usage=self._usage)


class UndeclaredModel(ScriptedModel):
    """An adapter that silently ignores limits -- must never run unattended."""

    def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
        kwargs.setdefault(
            "capabilities", ModelAdapterCapabilities(supports_request_limits=False)
        )
        super().__init__(**kwargs)


def _limits(**kwargs) -> BudgetLimits:
    base = {"request_count": 5, "input_tokens": 8000, "output_tokens": 2000}
    base.update(kwargs)
    return BudgetLimits(**base)


# --- budget store invariants -------------------------------------------------


@pytest.mark.asyncio
async def test_a_reservation_covers_every_dimension_or_none(budget) -> None:
    """The all-or-nothing rule: no half-funded step may exist."""

    ok = await budget.reserve(
        attempt_id="a1", scope="autonomy", limits=_limits(), units={"request_count": 1}
    )
    assert ok.ok is True
    # Output tokens would exceed the cap, so the whole reservation must fail
    # rather than proceed with a request but no output allowance.
    denied = await budget.reserve(
        attempt_id="a2",
        scope="autonomy",
        limits=_limits(output_tokens=500),
        units={"request_count": 1, "output_tokens": 10_000},
    )
    assert denied.ok is False
    assert denied.reason == "budget_exhausted"
    assert denied.exhausted
    held = await budget.snapshot(scope="autonomy")
    # a2 left nothing behind: no reserved row, no partial hold.
    assert held["held"]["request_count"] == 1


@pytest.mark.asyncio
async def test_a_reservation_always_costs_at_least_one_request(budget) -> None:
    """A step that asks for zero requests is still a request."""

    result = await budget.reserve(
        attempt_id="a1", scope="autonomy", limits=_limits(), units={}
    )
    assert result.ok is True
    held = await budget.snapshot(scope="autonomy")
    assert held["held"]["request_count"] == 1


@pytest.mark.asyncio
async def test_unreported_usage_is_charged_the_full_reservation(budget) -> None:
    """Writing 0 for an unmeasured call is how real money gets refunded."""

    await budget.reserve(
        attempt_id="a1",
        scope="autonomy",
        limits=_limits(),
        units={"request_count": 1, "input_tokens": 800, "output_tokens": 400},
    )
    # usage=None: the provider told us nothing.
    await budget.settle(attempt_id="a1", usage=None)
    held = await budget.snapshot(scope="autonomy")
    assert held["held"]["request_count"] == 1
    assert held["held"]["input_tokens"] == 800
    assert held["held"]["output_tokens"] == 400


@pytest.mark.asyncio
async def test_exact_usage_settles_to_what_the_provider_reported(budget) -> None:
    await budget.reserve(
        attempt_id="a1",
        scope="autonomy",
        limits=_limits(),
        units={"request_count": 1, "input_tokens": 800, "output_tokens": 400},
    )
    await budget.settle(
        attempt_id="a1",
        usage=ModelUsage(
            request_count=1, input_tokens=120, output_tokens=95, tokens_are_exact=True
        ),
    )
    held = await budget.snapshot(scope="autonomy")
    assert held["held"]["input_tokens"] == 120
    assert held["held"]["output_tokens"] == 95


@pytest.mark.asyncio
async def test_an_unknown_charge_keeps_holding_its_units(budget) -> None:
    """RT-11: uncertainty must not become capacity."""

    await budget.reserve(
        attempt_id="a1",
        scope="autonomy",
        limits=_limits(),
        units={"request_count": 1, "output_tokens": 200},
    )
    await budget.mark_unknown(attempt_id="a1")
    held = await budget.snapshot(scope="autonomy")
    assert held["held"]["request_count"] == 1
    assert held["held"]["output_tokens"] == 200
    # And the next step cannot spend that same unit.
    denied = await budget.reserve(
        attempt_id="a2", scope="autonomy", limits=_limits(request_count=1), units={}
    )
    assert denied.ok is False


@pytest.mark.asyncio
async def test_release_returns_capacity_but_only_for_undispatched_work(budget) -> None:
    await budget.reserve(attempt_id="a1", scope="autonomy", limits=_limits(), units={})
    await budget.release(attempt_id="a1")
    held = await budget.snapshot(scope="autonomy")
    assert held["held"]["request_count"] == 0
    # A released row is terminal for release purposes: marking it unknown
    # afterwards must not resurrect a hold for work that never happened.
    await budget.mark_unknown(attempt_id="a1")
    held_again = await budget.snapshot(scope="autonomy")
    assert held_again["held"]["request_count"] == 0


@pytest.mark.asyncio
async def test_budget_scopes_do_not_steal_from_each_other(budget) -> None:
    """Manual and autonomous steps have separate scopes, one shared ceiling."""

    await budget.reserve(
        attempt_id="a1", scope="autonomy", limits=_limits(request_count=1), units={}
    )
    # autonomy is now empty, but a manual step has its own allowance.
    manual = await budget.reserve(
        attempt_id="m1", scope="manual", limits=_limits(request_count=1), units={}
    )
    assert manual.ok is True
    autonomy = await budget.snapshot(scope="autonomy")
    manual_view = await budget.snapshot(scope="manual")
    assert autonomy["held"]["request_count"] == 1
    assert manual_view["held"]["request_count"] == 1


@pytest.mark.asyncio
async def test_an_uncharged_dimension_is_not_written_as_zero_settlement(budget) -> None:
    """A missing usage side must not settle that dimension to 0."""

    await budget.reserve(
        attempt_id="a1",
        scope="autonomy",
        limits=_limits(),
        units={"request_count": 1, "input_tokens": 500, "output_tokens": 300},
    )
    # Only output was measured. Input is unknown, so it keeps its reservation.
    await budget.settle(
        attempt_id="a1",
        usage=ModelUsage(
            request_count=1, input_tokens=None, output_tokens=42, tokens_are_exact=False
        ),
    )
    held = await budget.snapshot(scope="autonomy")
    assert held["held"]["input_tokens"] == 500, "未知的输入 token 不能按 0 结算"
    assert held["held"]["output_tokens"] == 42


@pytest.mark.asyncio
async def test_reconcile_appends_rather_than_overwrites(budget, engine) -> None:
    """A human correction is readable, AND it releases the units it resolved.

    The audit half is the original claim: the reservation that was once uncertain
    must stay legible, so ``reserved_units`` keeps the figure that was reserved
    next to the ``charged_units`` the human supplied, plus a ``settled_at`` stamp.

    The half that was missing: reconciliation has to *release*. It used to leave
    the ``unknown`` row untouched and write the correction into a separate
    ``reconciled:<scope>`` scope. ``_encumbered`` filters on ``scope``, so that
    correction was never summed and the ``unknown`` hold lasted forever -- five
    timed-out attempts could consume a whole daily budget with nothing ever
    charged. A test that only counted states per attempt passed throughout.
    """

    await budget.reserve(attempt_id="a1", scope="autonomy", limits=_limits(), units={})
    await budget.mark_unknown(attempt_id="a1")
    held_before = (await budget.snapshot(scope="autonomy"))["held"]
    assert held_before["request_count"] == 1, "the unknown row must hold first"

    await budget.reconcile(
        attempt_id="a1",
        charged_units={"request_count": 1, "input_tokens": 10, "output_tokens": 10},
        note="provider invoice",
    )
    from sqlalchemy import text

    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT accounting_state, reserved_units, charged_units, dimension"
                    " FROM activity_budget_entries"
                    " WHERE attempt_id = 'a1' AND scope = 'autonomy'"
                )
            )
        ).all()
    states = {str(state) for state, _, _, _ in rows}
    assert states == {"settled"}, f"the unknown hold must be resolved, got {states}"
    # The uncertainty is still readable: the reserved figure survives beside the
    # charged one, so a reader can see the number was once unknown and by how much.
    reserved_by_dim = {str(dim): int(res or 0) for _, res, _, dim in rows}
    charged_by_dim = {str(dim): int(ch or 0) for _, _, ch, dim in rows}
    # `units={}` reserves no tokens: only the implied request_count.
    assert reserved_by_dim["request_count"] == 1
    assert charged_by_dim["input_tokens"] == 10

    # Released: the units no longer count against the cap.
    held_after = (await budget.snapshot(scope="autonomy"))["held"]
    assert held_after["input_tokens"] == 10, held_after
    assert held_after["output_tokens"] == 10, held_after

    # And the correction is still on the record, in its own scope, holding nothing.
    async with engine.connect() as conn:
        audit = (
            await conn.execute(
                text(
                    "SELECT accounting_state, COUNT(*) FROM activity_budget_entries"
                    " WHERE attempt_id = 'a1' AND scope = 'reconciled:autonomy'"
                    " GROUP BY accounting_state"
                )
            )
        ).all()
    assert {str(s) for s, _ in audit} == {"released"}, audit


def test_period_id_follows_the_local_calendar_day() -> None:
    """A budget day is a human boundary, so it is the local date, not UTC."""

    assert period_id_for(NOW) == NOW.astimezone().strftime("%Y-%m-%d")


# --- config ------------------------------------------------------------------


def test_budget_limits_default_small_and_reject_nonsense(monkeypatch) -> None:
    for name in (
        "SORA_BUDGET_REQUESTS",
        "SORA_BUDGET_INPUT_TOKENS",
        "SORA_BUDGET_OUTPUT_TOKENS",
    ):
        monkeypatch.delenv(name, raising=False)
    defaults = autonomy_budget_limits()
    assert defaults.request_count == 20
    assert defaults.output_tokens == 8000

    monkeypatch.setenv("SORA_BUDGET_REQUESTS", "3")
    assert autonomy_budget_limits().request_count == 3
    # A typo must not silently become "unlimited".
    monkeypatch.setenv("SORA_BUDGET_REQUESTS", "many")
    assert autonomy_budget_limits().request_count == 20
    monkeypatch.setenv("SORA_BUDGET_REQUESTS", "-5")
    assert autonomy_budget_limits().request_count == 20


# --- the step path on the paid route -----------------------------------------


def _service(engine, clock, *, model=None, limits=None, policy=None) -> ActivityStepService:
    activity = ActivityStore(engine)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id=RUNTIME_ID,
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=limits or _limits(),
    )
    if model is not None:
        service.register_executor(
            ModelStepExecutor(
                kind="story",
                model=model,
                policy=policy or ControlledCallPolicy(require_usage_reporting=False),
            )
        )
    return service


@pytest.mark.asyncio
async def test_a_paid_step_reserves_settles_and_commits(engine, clock) -> None:
    activity = ActivityStore(engine)
    project = await activity.create_story(title="片段集", owner="shared")
    model = ScriptedModel(
        usage=ModelUsage(request_count=1, input_tokens=90, output_tokens=40, tokens_are_exact=True)
    )
    service = _service(engine, clock, model=model)

    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="story",
            actor="user",
            trigger="manual",
            idempotency_key="paid-01",
            expected_project_revision=int(project["revision"]),
            input_refs=({"source_id": await citable_source(engine), "revision": 1},),
        )
    )
    assert snapshot.phase == "succeeded"
    # Exactly one request crossed the wire, with limits attached and no tools.
    assert len(model.calls) == 1
    call = model.calls[0]
    assert call["limits"] is not None
    assert call["limits"].max_output_tokens == ControlledCallPolicy().max_output_tokens
    assert call["tools"] is None
    held = await ActivityBudgetStore(engine, clock=clock).snapshot(scope="manual")
    assert held["held"]["request_count"] == 1
    assert held["held"]["output_tokens"] == 40


@pytest.mark.asyncio
async def test_a_measured_ceiling_breach_refuses_the_next_step_before_reserving(
    engine, clock
) -> None:
    """Evidence about this gateway outranks a declared capability.

    The refusal must happen before any reservation and before the wire, because
    the whole point of the ceiling is that the step is bounded work; re-dispatching
    against a promise already shown false would just spend again.
    """

    activity = ActivityStore(engine)
    project = await activity.create_story(title="片段集", owner="shared")
    model = ScriptedModel()
    model.ceiling_breach = "billed 204 output tokens against a requested ceiling of 32"
    service = _service(engine, clock, model=model)

    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="story",
            actor="user",
            trigger="manual",
            idempotency_key="paid-breach-01",
            expected_project_revision=int(project["revision"]),
            input_refs=({"source_id": await citable_source(engine), "revision": 1},),
        )
    )
    assert snapshot.phase == "failed"
    assert snapshot.reason_code == "provider_unconfigured"
    assert model.calls == [], "拒绝要发生在任何请求之前"
    held = await ActivityBudgetStore(engine, clock=clock).snapshot(scope="manual")
    assert held["held"]["request_count"] == 0, "拒绝不得留下占用"


@pytest.mark.asyncio
async def test_an_exhausted_budget_stops_the_step_before_any_request(engine, clock) -> None:
    activity = ActivityStore(engine)
    project = await activity.create_story(title="片段集", owner="shared")
    model = ScriptedModel()
    service = _service(engine, clock, model=model, limits=_limits(request_count=0))

    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="story",
            actor="user",
            trigger="manual",
            idempotency_key="paid-02",
            expected_project_revision=int(project["revision"]),
            input_refs=({"source_id": await citable_source(engine), "revision": 1},),
        )
    )
    assert snapshot.phase == "failed"
    assert snapshot.reason_code == "budget_exhausted"
    assert snapshot.completed_artifact_id is None
    assert model.calls == [], "预算不足时不得发出任何请求"
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None and len(after["versions"]) == 0


@pytest.mark.asyncio
async def test_an_adapter_that_declares_no_limits_is_refused(engine, clock) -> None:
    """RT-15: never trust an adapter that cannot honour the ceiling."""

    activity = ActivityStore(engine)
    project = await activity.create_story(title="片段集", owner="shared")
    model = UndeclaredModel()
    service = _service(engine, clock, model=model)

    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="story",
            actor="user",
            trigger="manual",
            idempotency_key="paid-03",
            expected_project_revision=int(project["revision"]),
            input_refs=({"source_id": await citable_source(engine), "revision": 1},),
        )
    )
    assert snapshot.phase == "failed"
    assert snapshot.reason_code == "provider_unconfigured"
    assert model.calls == []
    held = await ActivityBudgetStore(engine, clock=clock).snapshot(scope="manual")
    assert held["held"]["request_count"] == 0, "被拒绝的适配器不得占用预算"


@pytest.mark.asyncio
async def test_a_failed_paid_request_keeps_its_budget_as_unknown(engine, clock) -> None:
    """A timeout may have been billed; the units stay held."""

    activity = ActivityStore(engine)
    project = await activity.create_story(title="片段集", owner="shared")
    model = ScriptedModel(fail=True)
    service = _service(engine, clock, model=model)

    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="story",
            actor="user",
            trigger="manual",
            idempotency_key="paid-04",
            expected_project_revision=int(project["revision"]),
            input_refs=({"source_id": await citable_source(engine), "revision": 1},),
        )
    )
    assert snapshot.phase == "failed"
    assert snapshot.completed_artifact_id is None
    assert len(model.calls) == 1, "只发一次，不自动重试"
    held = await ActivityBudgetStore(engine, clock=clock).snapshot(scope="manual")
    assert held["held"]["request_count"] == 1, "失败不是免费"


@pytest.mark.asyncio
async def test_with_no_provider_there_is_no_executor_and_no_request(engine, clock) -> None:
    """RT-13: zero Provider means the step kind does not exist at all."""

    activity = ActivityStore(engine)
    project = await activity.create_story(title="片段集", owner="shared")
    service = _service(engine, clock, model=None)

    with pytest.raises(StepError) as excinfo:
        service.normalize(
            project_id=str(project["project_id"]),
            activity_kind="story",
            idempotency_key="paid-05",
            expected_project_revision=int(project["revision"]),
        )
    assert excinfo.value.code == "invalid_request"
    assert "unknown activity kind" in str(excinfo.value)


@pytest.mark.asyncio
async def test_a_model_step_sees_only_its_own_project(engine, clock) -> None:
    """No chat history, no private inner: the input is her own project."""

    activity = ActivityStore(engine)
    project = await activity.create_story(title="片段集", owner="shared")
    await activity.append_contribution(
        project_id=str(project["project_id"]),
        author="user",
        content="第一章：她答应每周给薄荷浇水。",
    )
    refreshed = await activity.get_project(str(project["project_id"]))
    assert refreshed is not None
    model = ScriptedModel()
    service = _service(engine, clock, model=model)

    await service.execute(
        StepCommand(
            project_id=str(refreshed["project_id"]),
            activity_kind="story",
            actor="user",
            trigger="manual",
            idempotency_key="paid-06",
            expected_project_revision=int(refreshed["revision"]),
            input_refs=({"source_id": await citable_source(engine), "revision": 1},),
        )
    )
    sent = model.calls[0]["user_text"]
    assert "薄荷" in sent
    assert "history" not in model.calls[0] or model.calls[0]["history"] == []
