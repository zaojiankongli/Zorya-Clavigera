"""B2: the life heartbeat.

The loop owns scheduling only, so every property here is about scheduling:

- Off until explicitly enabled (config default, strict spellings).
- One merged tick per wake: an 8-hour clock jump yields ONE callback with
  ``merged_intervals=479`` (interval 60s), never 480 compensations.
- Gates (busy / pending tools / sealed vault) execute nothing and defer:
  the deferred window folds into the next successful tick.
- ``stop()`` cancels promptly, and app.py must stop the loop before closing
  the gateway/engine (structural pin on the shutdown order).
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest

from sora.application.life_loop import LifeLoop, LifeTickOutcome
from sora.config import autonomy_enabled
from sora.ports.clock import FakeClock

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_autonomy_is_off_until_explicitly_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SORA_AUTONOMY_ENABLED", raising=False)
    assert autonomy_enabled() is False
    for spelling in ("1", "true", "TRUE", "yes", "on"):
        monkeypatch.setenv("SORA_AUTONOMY_ENABLED", spelling)
        assert autonomy_enabled() is True, spelling
    for spelling in ("0", "false", "", " maybe", "off"):
        monkeypatch.setenv("SORA_AUTONOMY_ENABLED", spelling)
        assert autonomy_enabled() is False, repr(spelling)


@pytest.mark.asyncio
async def test_a_tick_runs_the_callback_at_the_clock_instant() -> None:
    clock = FakeClock(datetime(2026, 9, 29, 10, 0, tzinfo=UTC))
    seen: list[datetime] = []

    async def on_tick(now: datetime) -> None:
        seen.append(now)

    loop = LifeLoop(clock=clock, interval_s=60.0, on_tick=on_tick)
    first = await loop.tick_once()
    assert first == LifeTickOutcome(ran=True, reason="ran", merged_intervals=0)
    assert seen == [datetime(2026, 9, 29, 10, 0, tzinfo=UTC)]


@pytest.mark.asyncio
async def test_an_eight_hour_jump_is_one_merged_tick_not_480() -> None:
    clock = FakeClock(datetime(2026, 9, 29, 10, 0, tzinfo=UTC))
    calls: list[datetime] = []

    async def on_tick(now: datetime) -> None:
        calls.append(now)

    loop = LifeLoop(clock=clock, interval_s=60.0, on_tick=on_tick)
    await loop.tick_once()
    clock.advance(hours=8)
    second = await loop.tick_once()

    # Two wakes, two callbacks -- the second wake is ONE merged tick covering
    # the whole 8-hour gap, never 480 per-interval compensations.
    assert len(calls) == 2
    assert calls[1] == datetime(2026, 9, 29, 18, 0, tzinfo=UTC)
    assert second.ran is True
    assert second.merged_intervals == 479  # 8*60 boundaries minus the one being run


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("gate_name", "expected_reason"),
    [("busy", "busy"), ("tools_pending", "pending_tools"), ("vault_open", "vault")],
)
async def test_gated_ticks_execute_nothing(gate_name: str, expected_reason: str) -> None:
    clock = FakeClock(datetime(2026, 9, 29, 10, 0, tzinfo=UTC))
    calls: list[datetime] = []

    async def on_tick(now: datetime) -> None:
        calls.append(now)

    gates: dict[str, bool] = {gate_name: True}
    loop = LifeLoop(
        clock=clock,
        interval_s=60.0,
        on_tick=on_tick,
        busy=lambda: gates.get("busy", False),
        tools_pending=lambda: gates.get("tools_pending", False),
        vault_open=lambda: not gates.get("vault_open", False),
    )
    outcome = await loop.tick_once()
    assert outcome == LifeTickOutcome(ran=False, reason=expected_reason)
    assert calls == []

    # Deferred, not lost: once the gate clears, the next tick runs. Nothing was
    # ever executed before, so there is no missed window to fold (merged 0).
    gates[gate_name] = False
    clock.advance(hours=8)
    resumed = await loop.tick_once()
    assert resumed.ran is True and len(calls) == 1
    assert resumed.merged_intervals == 0

    # A gate AFTER a successful tick folds the gated window into the next run.
    gates[gate_name] = True
    clock.advance(hours=8)
    gated_again = await loop.tick_once()
    assert gated_again.ran is False and len(calls) == 1
    gates[gate_name] = False
    clock.advance(hours=1)
    folded = await loop.tick_once()
    assert folded.ran is True and len(calls) == 2
    assert folded.merged_intervals == 539  # 9h = 540 boundaries minus the one being run


@pytest.mark.asyncio
async def test_busy_wins_the_reason_order_when_every_gate_is_closed() -> None:
    """The reason vocabulary is a closed set with a fixed evaluation order."""

    clock = FakeClock(datetime(2026, 9, 29, 10, 0, tzinfo=UTC))
    loop = LifeLoop(
        clock=clock,
        busy=lambda: True,
        tools_pending=lambda: True,
        vault_open=lambda: False,
    )
    outcome = await loop.tick_once()
    assert outcome.reason == "busy"


@pytest.mark.asyncio
async def test_async_gates_are_awaited_not_read_as_truthy() -> None:
    """The real assembly's gates are async DB reads; a coroutine is always
    truthy, so reading one un-awaited deferred every tick forever and made the
    production heartbeat a no-op that no sync-fake test could see."""

    clock = FakeClock(datetime(2026, 9, 29, 10, 0, tzinfo=UTC))
    ran: list[datetime] = []

    async def on_tick(now: datetime) -> None:
        ran.append(now)

    async def tools_pending() -> int:
        return 0

    async def vault_open() -> bool:
        return True

    loop = LifeLoop(
        clock=clock,
        on_tick=on_tick,
        tools_pending=tools_pending,
        vault_open=vault_open,
    )
    outcome = await loop.tick_once()
    assert outcome.ran is True and len(ran) == 1

    async def busy_now() -> bool:
        return True

    loop._busy = busy_now  # noqa: SLF001 - the property under test is gate resolution
    deferred = await loop.tick_once()
    assert deferred.ran is False and deferred.reason == "busy"
    assert len(ran) == 1


@pytest.mark.asyncio
async def test_start_and_stop_cancel_promptly() -> None:
    clock = FakeClock(datetime(2026, 9, 29, 10, 0, tzinfo=UTC))
    calls: list[datetime] = []

    async def on_tick(now: datetime) -> None:
        calls.append(now)

    loop = LifeLoop(clock=clock, interval_s=0.02, on_tick=on_tick)
    task = loop.start()
    assert task is not None and loop.running()
    await asyncio.sleep(0.1)
    ticks_before_stop = len(calls)
    assert ticks_before_stop >= 1

    await loop.stop()
    assert loop.running() is False
    await asyncio.sleep(0.1)
    assert len(calls) == ticks_before_stop, "no ticks after stop() returns"
    assert await loop.stop() is None  # idempotent


def test_app_stops_the_heartbeat_before_closing_gateway_and_engine() -> None:
    """Structural pin on the A5 shutdown order (loop -> gateway -> engine)."""

    source = (REPO_ROOT / "core" / "src" / "sora" / "app.py").read_text(encoding="utf-8")
    # The names are read off the runtime bundle after the S2b extraction (the
    # assembly became ``assemble_runtime``; serving and shutdown run in ``run_forever``
    # and use its ``runtime``). The ORDER is what this pins, and it is unchanged.
    stop_at = source.find("await runtime.life_loop.stop()")
    gateway_at = source.find("await runtime.gateway.close()")
    engine_at = source.find("await dispose_engine(engine)")
    assert 0 < stop_at < gateway_at < engine_at, (stop_at, gateway_at, engine_at)
    # The loop task still only starts behind an explicit permission: the
    # operator's env flag OR the user's last recorded decision (R12's ledger).
    # Default off is unchanged -- env unset plus an empty ledger folds to
    # enabled=False, which heartbeat_should_run refuses to start on. The pin
    # follows the gate, so a revert to an unconditional start fails here.
    assert (
        "if heartbeat_should_run(autonomy_enabled(), rt.ctx.autonomy_policy):" in source
    )
    assert "rt.life_loop.start()" in source
    # The pending-tools gate is an async COUNT: awaited in the tick, passed as
    # the bare method to LifeLoop (which resolves awaitables). Both buggy
    # shapes -- an un-awaited call in the tick, and the same inside a lambda
    # handed to a sync gate -- shipped once and made the heartbeat a no-op;
    # this pin fails if either shape comes back.
    assert "pending_tools=await conversations.count_proposed_tools()" in source
    assert "tools_pending=conversations.count_proposed_tools," in source
    assert "count_proposed_tools()" not in source.replace(
        "pending_tools=await conversations.count_proposed_tools()", ""
    )


# --- B5: the heartbeat pushes what its producers proposed ---------------------


def test_app_wires_the_surface_broadcast_through_ctx_emit() -> None:
    """Assembly pin: the tick must announce new candidates via the funnel.

    Same shape as the shutdown-order pin above — the wiring lives in app.py's
    assembly, so the assertion reads the source. A revert to producers that
    only write rows (candidates nobody ever hears about) fails here.
    """

    source = (REPO_ROOT / "core" / "src" / "sora" / "app.py").read_text(encoding="utf-8")
    # The heartbeat resolves producers through the registry (§A1) and
    # surfaces every report with candidates; the pinned invariant is the
    # broadcast call inside the tick loop, not a named variable.
    tick = source.split("async def _life_tick")[1].split("async def ")[0]
    assert "surface_new_candidates(ctx.emit, report)" in tick
    assert "_producer_registry.resolve(ctx)" in tick


@pytest.mark.asyncio
async def test_surface_broadcast_carries_the_new_candidates() -> None:
    from sora.application.life_loop import ProducerReport, surface_new_candidates

    sent: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        sent.append((type_, payload))

    candidate = {
        "candidate_id": "c-1",
        "kind": "intention_due",
        "reason": "到期的约定：交报告",
        "state": "proposed",
        "expires_at": "2026-09-29T11:00:00+00:00",
        "created_at": "2026-09-29T10:00:00+00:00",
        "source_evidence_id": "evidence-1",
    }
    await surface_new_candidates(emit, ProducerReport(proposed=1, candidates=(candidate,)))

    assert len(sent) == 1
    type_, payload = sent[0]
    assert type_ == "initiative.surface"
    assert payload == {"candidates": [candidate]}


@pytest.mark.asyncio
async def test_surface_broadcast_is_silent_when_there_is_nothing_to_say() -> None:
    from sora.application.life_loop import ProducerReport, surface_new_candidates

    sent: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        sent.append((type_, payload))

    await surface_new_candidates(emit, ProducerReport())  # nothing proposed
    await surface_new_candidates(
        None, ProducerReport(proposed=1, candidates=({"candidate_id": "c"},))
    )
    assert sent == []


@pytest.mark.asyncio
async def test_a_failing_broadcast_never_fails_the_tick() -> None:
    from sora.application.life_loop import ProducerReport, surface_new_candidates

    async def broken_emit(type_: str, payload: dict) -> None:
        raise RuntimeError("socket gone")

    await surface_new_candidates(
        broken_emit,
        ProducerReport(proposed=1, candidates=({"candidate_id": "c-1"},)),
    )
