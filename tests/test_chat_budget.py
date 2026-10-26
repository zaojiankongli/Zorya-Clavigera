"""Chat-scope budget guard (F1): user-driven model turns are accounted and capped.

The chat budget reuses the activity ledger with scope="chat", reserved per
model request (round), not per turn. What must hold:

1. A completed request settles its ledger row to the gateway's exact usage;
   dimensions the gateway did not report keep the reservation.
2. A request without a usage chunk charges the full reservation
   (unmeasured is not zero -- ledger semantics).
3. An exhausted budget refuses the send BEFORE any row is written, with an
   actionable message; the refusal itself spends nothing. A low cap still
   allows exactly that many real requests (per-request reservation).
4. The tool loop opens one ledger attempt per model request.
5. A controller without a budget (offline profile) writes no ledger rows.
6. Cancellation mid-flight holds that request's reservation as unknown
   instead of refunding it.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.conversation import ConversationStore, RunStatus
from sora.ports.model import ModelChunk, ModelUsage
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


class UsageModel:
    """Model double whose terminal chunk carries usage (or deliberately not)."""

    profile_id = "openai-compatible-default"
    supports_tools = False

    def __init__(self, usage: ModelUsage | None = None) -> None:
        self._usage = usage

    async def stream(self, *, system, history, user_text, tools=None):  # noqa: ANN001
        yield ModelChunk(text="好的。", done=False)
        yield ModelChunk(text="", done=True, usage=self._usage)


class ToolRuntime:
    """Auto-executes every proposal; no approvals, no visible defs."""

    async def propose(self, *, name: str, args: dict, run_id: str) -> dict:  # noqa: ANN001
        return {"requires_approval": False, "result": "ok"}


@pytest_asyncio.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    eng = await create_engine(tmp_path / "chat-budget.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def _wait_terminal(store: ConversationStore, run_id: str, tries: int = 400) -> None:
    for _ in range(tries):
        run = await store.get_run(run_id)
        if run is not None and run.status in {
            RunStatus.COMPLETE.value,
            RunStatus.CANCELLED.value,
            RunStatus.ERROR.value,
        }:
            return
        await asyncio.sleep(0.005)
    raise TimeoutError("run did not finish")


def _limits(**overrides: int) -> BudgetLimits:
    return BudgetLimits(
        request_count=overrides.get("request_count", 100),
        input_tokens=overrides.get("input_tokens", 1_000_000),
        output_tokens=overrides.get("output_tokens", 100_000),
    )


async def _ledger_rows(engine: AsyncEngine) -> list[tuple]:
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT attempt_id, dimension, reserved_units, charged_units, "
                "accounting_state FROM activity_budget_entries WHERE scope = 'chat' "
                "ORDER BY attempt_id, dimension"
            )
        )
        return list(result.all())


def _rows_by_attempt(rows: list[tuple]) -> dict[str, dict[str, tuple[int, int, str]]]:
    """attempt -> dimension -> (reserved, charged, state)."""

    out: dict[str, dict[str, tuple[int, int, str]]] = {}
    for aid, dim, reserved, charged, state in rows:
        out.setdefault(str(aid), {})[str(dim)] = (int(reserved), int(charged), str(state))
    return out


def _make_controller(
    engine: AsyncEngine,
    model,  # noqa: ANN001
    *,
    budget: ActivityBudgetStore | None,
    limits: BudgetLimits | None = None,
    tools: object | None = None,
) -> RunController:
    return RunController(
        ConversationStore(engine),
        model,
        emit=lambda *a, **k: asyncio.sleep(0),
        budget=budget,
        chat_budget_limits=(lambda: limits) if budget is not None else None,
        tools=tools,
    )


async def test_exact_usage_settles_the_ledger(engine: AsyncEngine) -> None:
    budget = ActivityBudgetStore(engine)
    usage = ModelUsage(
        request_count=1, input_tokens=1200, output_tokens=80, tokens_are_exact=True
    )
    controller = _make_controller(
        engine, UsageModel(usage), budget=budget, limits=_limits()
    )
    cid = await controller._store.create_conversation()
    result = await controller.send(conversation_id=cid, text="你好")
    await _wait_terminal(controller._store, result["run_id"])

    attempts = _rows_by_attempt(await _ledger_rows(engine))
    assert len(attempts) == 1
    dims = next(iter(attempts.values()))
    assert dims["request_count"] == (1, 1, "settled")
    assert dims["input_tokens"] == (len("你好") // 2 + 8000, 1200, "settled")
    assert dims["output_tokens"] == (512, 80, "settled")


async def test_missing_usage_keeps_the_reservation(engine: AsyncEngine) -> None:
    """A request the gateway did not account charges the full reservation."""

    budget = ActivityBudgetStore(engine)
    controller = _make_controller(
        engine, UsageModel(None), budget=budget, limits=_limits()
    )
    cid = await controller._store.create_conversation()
    result = await controller.send(conversation_id=cid, text="你好")
    await _wait_terminal(controller._store, result["run_id"])

    attempts = _rows_by_attempt(await _ledger_rows(engine))
    dims = next(iter(attempts.values()))
    assert dims["request_count"] == (1, 1, "settled")
    # No report: every dimension keeps what was reserved.
    assert dims["input_tokens"][0] == dims["input_tokens"][1] > 0
    assert dims["output_tokens"][0] == dims["output_tokens"][1] > 0


async def test_exhausted_budget_refuses_before_any_row(engine: AsyncEngine) -> None:
    budget = ActivityBudgetStore(engine)
    # Cap of 1 request: the first turn is exactly allowed (per-request
    # reservation), the second turn cannot reserve and must refuse.
    controller = _make_controller(
        engine,
        UsageModel(
            ModelUsage(request_count=1, input_tokens=10, output_tokens=5,
                       tokens_are_exact=True)
        ),
        budget=budget,
        limits=_limits(request_count=1),
    )
    cid = await controller._store.create_conversation()
    first = await controller.send(conversation_id=cid, text="第一条")
    await _wait_terminal(controller._store, first["run_id"])

    msg_count_before = len(await controller._store.history(cid, limit=50))
    try:
        await controller.send(conversation_id=cid, text="第二条")
    except ValueError as exc:
        assert "聊天预算" in str(exc)
    else:
        raise AssertionError("second send should have been refused")

    # The refusal persisted nothing and charged nothing new.
    assert len(await controller._store.history(cid, limit=50)) == msg_count_before
    attempts = _rows_by_attempt(await _ledger_rows(engine))
    assert len(attempts) == 1, "refusal must not create a second attempt"


async def test_no_budget_controller_writes_no_ledger_rows(engine: AsyncEngine) -> None:
    """Offline assembly: budget None -> the whole path is inert."""

    controller = _make_controller(
        engine,
        UsageModel(ModelUsage(request_count=1, tokens_are_exact=True)),
        budget=None,
    )
    cid = await controller._store.create_conversation()
    result = await controller.send(conversation_id=cid, text="你好")
    await _wait_terminal(controller._store, result["run_id"])
    assert await _ledger_rows(engine) == []


async def test_tool_loop_opens_one_attempt_per_request(engine: AsyncEngine) -> None:
    """Two model requests (tool round + final) charge two requests."""

    class TwoRoundModel(UsageModel):
        def __init__(self) -> None:
            super().__init__(
                ModelUsage(request_count=1, input_tokens=500, output_tokens=60,
                           tokens_are_exact=True)
            )
            self.calls = 0

        async def stream(self, *, system, history, user_text, tools=None):  # noqa: ANN001
            self.calls += 1
            if self.calls == 1:
                yield ModelChunk(
                    text="",
                    done=False,
                    tool_call={"id": "c1", "name": "notify", "arguments": {}},
                )
                return
            async for chunk in super().stream(
                system=system, history=history, user_text=user_text, tools=tools
            ):
                yield chunk

    budget = ActivityBudgetStore(engine)
    model = TwoRoundModel()
    controller = _make_controller(
        engine, model, budget=budget, limits=_limits(), tools=ToolRuntime()
    )
    cid = await controller._store.create_conversation()
    result = await controller.send(conversation_id=cid, text="提醒我喝水")
    await _wait_terminal(controller._store, result["run_id"])
    assert model.calls == 2

    attempts = _rows_by_attempt(await _ledger_rows(engine))
    assert len(attempts) == 2, "one ledger attempt per model request"
    charged_requests = sorted(
        dims["request_count"][1] for dims in attempts.values()
    )
    assert charged_requests == [1, 1]
    # Both attempts settled with their round's exact input.
    assert all(
        dims["request_count"][2] == "settled" for dims in attempts.values()
    )


async def test_cancelled_request_holds_reservation_as_unknown(engine: AsyncEngine) -> None:
    """A cancel mid-flight may have been billed: hold, never refund."""

    parked = asyncio.Event()

    class HangingModel:
        profile_id = "openai-compatible-default"
        supports_tools = False

        async def stream(self, *, system, history, user_text, tools=None):  # noqa: ANN001
            yield ModelChunk(text="开", done=False)
            # P-237: tell the test the loop is parked HERE, mid-stream.
            # A cancel at this moment is a cancel of a dispatched call; a
            # cancel earlier is a cancel of a guess.
            parked.set()
            await asyncio.sleep(30)
            yield ModelChunk(text="", done=True)

    budget = ActivityBudgetStore(engine)
    controller = _make_controller(
        engine, HangingModel(), budget=budget, limits=_limits()
    )
    cid = await controller._store.create_conversation()
    result = await controller.send(conversation_id=cid, text="讲个长故事")
    # P-237: the 0.2 s here was a guess about prompt-assembly time. Under a
    # loaded full-suite run the cancel landed BEFORE the stream loop started,
    # so the row settled instead of holding as unknown (measured: red in two
    # consecutive full runs, green alone). Wait for the model to say it is
    # parked mid-stream; that is a fact.
    await asyncio.wait_for(parked.wait(), timeout=20)
    await controller.cancel(result["run_id"])
    await _wait_terminal(controller._store, result["run_id"])

    attempts = _rows_by_attempt(await _ledger_rows(engine))
    assert len(attempts) == 1
    dims = next(iter(attempts.values()))
    assert dims["request_count"][2] == "unknown"
    # mark_unknown leaves charged at 0 but holds the reservation: the
    # encumbered reading is max(reserved, charged), so the budget stays spent.
    assert dims["request_count"][0] == 1
    assert dims["input_tokens"][0] > 0


async def test_usage_request_probe_only_fires_for_supporting_adapters(
    engine: AsyncEngine,
) -> None:
    """The runtime asks for stream usage only when budget + adapter allow it.

    Older doubles and the offline model keep their exact call shape: the probe
    is `supports_usage_request`, and without it `stream()` is called with the
    pre-guard arguments only.
    """

    class RecordingModel:
        profile_id = "openai-compatible-default"
        supports_tools = False

        def __init__(self, *, supports_usage: bool) -> None:
            if supports_usage:
                # Declared the way the runtime probes for it.
                type(self).supports_usage_request = True
            else:
                type(self).supports_usage_request = False
            self.calls: list[dict] = []

        async def stream(self, *, system, history, user_text, tools=None, **kw):  # noqa: ANN001
            self.calls.append(kw)
            yield ModelChunk(text="好", done=False)
            yield ModelChunk(
                text="",
                done=True,
                usage=ModelUsage(
                    request_count=1, input_tokens=10, output_tokens=3,
                    tokens_are_exact=True,
                ),
            )

    from sora.application.activity_budget import ActivityBudgetStore as ABS

    for supports_usage in (True, False):
        budget = ABS(engine)
        model = RecordingModel(supports_usage=supports_usage)
        controller = _make_controller(
            engine, model, budget=budget, limits=_limits()
        )
        cid = await controller._store.create_conversation()
        result = await controller.send(conversation_id=cid, text="探针")
        await _wait_terminal(controller._store, result["run_id"])
        assert model.calls, "model was never called"
        want_seen = any(kw.get("want_usage") for kw in model.calls)
        assert want_seen == supports_usage

    # Without a budget the ask never happens, even on a supporting adapter.
    budget = ActivityBudgetStore(engine)
    model = RecordingModel(supports_usage=True)
    controller = _make_controller(engine, model, budget=None)
    cid = await controller._store.create_conversation()
    result = await controller.send(conversation_id=cid, text="无预算")
    await _wait_terminal(controller._store, result["run_id"])
    assert not any(kw.get("want_usage") for kw in model.calls)
