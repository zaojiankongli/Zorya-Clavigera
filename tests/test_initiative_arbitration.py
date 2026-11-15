from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.application.life import (
    InitiativeArbiter,
    InitiativeStore,
)
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    engine = await create_engine(tmp_path / "initiative.db")
    await apply_migrations(engine)
    yield InitiativeStore(engine)
    await dispose_engine(engine)


def _at_local(hour: int, minute: int = 0) -> datetime:
    """Today at `hour:minute` in the machine's own local timezone (aware)."""

    return datetime.now().astimezone().replace(
        hour=hour, minute=minute, second=0, microsecond=0
    )


def _now() -> datetime:
    """Deterministic anchor: local 14:00 today, machine-local and aware.

    The arbiter judges quiet hours on the machine-local wall clock
    (23:00-07:00 by default), so anchoring tests to a UTC "now" made every
    verdict time-of-day dependent: between 23:00 and 07:00 local the suite
    flipped to quiet_hours. Local 14:00 is unambiguously outside that window
    in any timezone at any hour; derive every other timestamp from this
    anchor with timedelta (and pass it to propose() too, since arbitrate()
    compares expiry as ISO strings and mixed offsets break that compare).
    """

    return _at_local(14)


@pytest.mark.asyncio
async def test_user_turn_preemption_defers_all_proposed(store: InitiativeStore) -> None:
    base = _now()
    first = await store.propose(kind="follow_up", reason="该问候了", now=base)
    await store.propose(kind="care", reason="该提醒喝水了", now=base)

    deferred_count = await store.preempt_pending()

    assert deferred_count == 2
    assert await store.list_proposed() == []
    # Deferred, not lost: the candidate keeps an audit trail for later surfacing.
    gate = await store.arbitrate(
        first["candidate_id"], arbiter=InitiativeArbiter(), now=base
    )
    assert gate.reason in {"allowed", "cooldown", "daily_budget"}
    assert await store.preempt_pending() == 0


@pytest.mark.asyncio
async def test_proposed_candidates_come_back_newest_first(store: InitiativeStore) -> None:
    """浮窗气泡取 `allowedInitiatives[0]`，而那个 computed 只做 filter、不改顺序：
    「最新一条」靠 Core 的 `list_proposed` 按 created_at 降序返回
    （docs/compose/spec/b5-initiative-surface-push-20261005.md 把这条顺序写成约定）。
    顺序一改，气泡就会推一条更旧的提议。"""

    base = _now()
    oldest = await store.propose(kind="follow_up", reason="最早的一条", now=base)
    middle = await store.propose(
        kind="care", reason="中间的一条", now=base + timedelta(minutes=5)
    )
    newest = await store.propose(
        kind="follow_up", reason="最新的一条", now=base + timedelta(minutes=10)
    )

    listed = await store.list_proposed()
    assert [item["candidate_id"] for item in listed] == [
        newest["candidate_id"],
        middle["candidate_id"],
        oldest["candidate_id"],
    ]


@pytest.mark.asyncio
async def test_arbiter_allows_and_records_first_surface(store: InitiativeStore) -> None:
    base = _now()
    candidate = await store.propose(
        kind="follow_up", reason="初次主动", now=base, expires_in=timedelta(hours=2)
    )
    decision = await store.arbitrate(
        candidate["candidate_id"],
        arbiter=InitiativeArbiter(),
        now=base,
    )
    assert decision.allowed is True
    assert decision.reason == "allowed"


@pytest.mark.asyncio
async def test_arbiter_busy_and_pending_tools_hold(store: InitiativeStore) -> None:
    candidate = await store.propose(
        kind="follow_up", reason="主动", expires_in=timedelta(hours=2)
    )

    busy = await store.arbitrate(
        candidate["candidate_id"], arbiter=InitiativeArbiter(), busy=True
    )
    assert (busy.allowed, busy.reason) == (False, "busy")

    tool_hold = await store.arbitrate(
        candidate["candidate_id"],
        arbiter=InitiativeArbiter(),
        pending_tools=1,
    )
    assert (tool_hold.allowed, tool_hold.reason) == (False, "pending_tools")


@pytest.mark.asyncio
async def test_arbiter_cooldown_holds_until_window_passes(store: InitiativeStore) -> None:
    base = _now()
    candidate = await store.propose(
        kind="follow_up", reason="主动", now=base, expires_in=timedelta(hours=2)
    )
    first = await store.arbitrate(
        candidate["candidate_id"], arbiter=InitiativeArbiter(), now=base
    )
    assert first.allowed is True

    too_soon = await store.arbitrate(
        candidate["candidate_id"],
        arbiter=InitiativeArbiter(),
        now=base + timedelta(minutes=10),
    )
    assert (too_soon.allowed, too_soon.reason) == (False, "cooldown")

    after = await store.arbitrate(
        candidate["candidate_id"],
        arbiter=InitiativeArbiter(),
        now=base + timedelta(minutes=40),
    )
    assert after.allowed is True


@pytest.mark.asyncio
async def test_arbiter_quiet_hours_use_local_window(store: InitiativeStore) -> None:
    real = datetime.now(UTC)
    candidate = await store.propose(
        kind="follow_up", reason="深夜主动", now=real, expires_in=timedelta(hours=2)
    )
    local_hour = real.astimezone().hour  # the arbiter must judge in local time
    inside = InitiativeArbiter(
        quiet_start_hour=local_hour % 24,
        quiet_end_hour=(local_hour + 1) % 24,
    )
    night = await store.arbitrate(candidate["candidate_id"], arbiter=inside, now=real)
    assert (night.allowed, night.reason) == (False, "quiet_hours")

    outside = InitiativeArbiter(
        quiet_start_hour=(local_hour + 2) % 24,
        quiet_end_hour=(local_hour + 3) % 24,
    )
    daytime = await store.arbitrate(candidate["candidate_id"], arbiter=outside, now=real)
    assert daytime.allowed is True


@pytest.mark.asyncio
async def test_arbiter_quiet_hours_block_both_window_shapes(store: InitiativeStore) -> None:
    """Deterministic quiet-hours contrast pairs for both window shapes.

    Unlike the dynamic test above (which only exercises whichever branch the
    real clock happens to select), this pins local-aware timestamps at fixed
    hours so both the overnight-wrapping window (start 23 > end 7) and the
    same-day window (start < end) run on every execution. Each blocked
    verdict is paired with proof that the very same candidate would be
    allowed just outside the window, so a regression that silently disables
    quiet hours (or silently blocks everything) cannot pass.
    """

    # Overnight-wrapping window (default 23 -> 7, start > end).
    wrapping = InitiativeArbiter()
    late_night = _at_local(23, 30)
    night_cand = await store.propose(
        kind="care", reason="跨午夜窗口", now=late_night, expires_in=timedelta(days=1)
    )
    blocked = await store.arbitrate(
        night_cand["candidate_id"], arbiter=wrapping, now=late_night
    )
    assert blocked.allowed is False
    assert blocked.reason == "quiet_hours"
    # Contrast: the same candidate, hours later (local 12:30 next day, outside
    # the window, still unexpired), is allowed and recorded.
    next_midday = late_night + timedelta(hours=13)
    allowed = await store.arbitrate(
        night_cand["candidate_id"], arbiter=wrapping, now=next_midday
    )
    assert (allowed.allowed, allowed.reason) == (True, "allowed")

    # Same-day window (12 -> 15, start < end).
    same_day = InitiativeArbiter(quiet_start_hour=12, quiet_end_hour=15)
    early_afternoon = _at_local(13)
    day_cand = await store.propose(
        kind="care", reason="同日下午窗口", now=early_afternoon, expires_in=timedelta(hours=6)
    )
    blocked_midday = await store.arbitrate(
        day_cand["candidate_id"], arbiter=same_day, now=early_afternoon
    )
    assert (blocked_midday.allowed, blocked_midday.reason) == (False, "quiet_hours")
    # Contrast: once the window closes (local 15:30), the same candidate is
    # allowed and recorded.
    after_window = _at_local(15, 30)
    allowed_midday = await store.arbitrate(
        day_cand["candidate_id"], arbiter=same_day, now=after_window
    )
    assert (allowed_midday.allowed, allowed_midday.reason) == (True, "allowed")


@pytest.mark.asyncio
async def test_arbiter_daily_budget_is_global(store: InitiativeStore) -> None:
    strict = InitiativeArbiter(daily_budget=2)
    base = _now()
    first = await store.propose(
        kind="a", reason="1", expires_in=timedelta(days=2), now=base
    )
    second = await store.propose(
        kind="b", reason="2", expires_in=timedelta(days=2), now=base
    )
    third = await store.propose(
        kind="c", reason="3", expires_in=timedelta(days=2), now=base
    )

    assert (
        await store.arbitrate(first["candidate_id"], arbiter=strict, now=base)
    ).allowed is True
    assert (
        await store.arbitrate(
            second["candidate_id"], arbiter=strict, now=base + timedelta(minutes=5)
        )
    ).allowed is True
    budget = await store.arbitrate(
        third["candidate_id"], arbiter=strict, now=base + timedelta(minutes=10)
    )
    assert (budget.allowed, budget.reason) == (False, "daily_budget")

    # Next day the budget resets (candidate must outlive the day for this check).
    tomorrow = await store.arbitrate(
        third["candidate_id"], arbiter=strict, now=base + timedelta(days=1)
    )
    assert tomorrow.allowed is True


@pytest.mark.asyncio
async def test_expired_and_terminal_states_fail_closed(store: InitiativeStore) -> None:
    base = _now()
    candidate = await store.propose(kind="follow_up", reason="过期候选", now=base)
    stale = await store.arbitrate(
        candidate["candidate_id"],
        arbiter=InitiativeArbiter(),
        now=base + timedelta(days=2),
    )
    assert (stale.allowed, stale.reason) == (False, "expired")

    await store.decide(candidate["candidate_id"], accept=True)
    decided = await store.arbitrate(
        candidate["candidate_id"], arbiter=InitiativeArbiter(), now=base
    )
    assert (decided.allowed, decided.reason) == (False, "state")


@pytest.mark.asyncio
async def test_multi_day_timeline_quiet_hours_and_budget_reset(store: InitiativeStore) -> None:
    """Two-day timeline: quiet hours hold at night, budget resets next day."""

    def local(hour: int, day: int = 0) -> datetime:
        anchor = datetime.now(UTC).astimezone()
        naive = anchor.replace(hour=hour, minute=0, second=0, microsecond=0) + timedelta(
            days=day
        )
        return naive.astimezone(UTC)

    arbiter = InitiativeArbiter(daily_budget=2, quiet_start_hour=22, quiet_end_hour=7)
    night_cand = await store.propose(
        kind="care", reason="夜间", now=local(10) - timedelta(hours=2), expires_in=timedelta(days=3)
    )
    first = await store.propose(kind="a", reason="1", now=local(10), expires_in=timedelta(days=3))
    second = await store.propose(kind="b", reason="2", now=local(10), expires_in=timedelta(days=3))
    third = await store.propose(kind="c", reason="3", now=local(10), expires_in=timedelta(days=3))

    night = await store.arbitrate(night_cand["candidate_id"], arbiter=arbiter, now=local(23))
    assert (night.allowed, night.reason) == (False, "quiet_hours")

    assert (
        await store.arbitrate(first["candidate_id"], arbiter=arbiter, now=local(10))
    ).allowed is True
    assert (
        await store.arbitrate(second["candidate_id"], arbiter=arbiter, now=local(11))
    ).allowed is True
    excess = await store.arbitrate(third["candidate_id"], arbiter=arbiter, now=local(12))
    assert (excess.allowed, excess.reason) == (False, "daily_budget")

    next_day = await store.arbitrate(third["candidate_id"], arbiter=arbiter, now=local(9, day=1))
    assert next_day.allowed is True


@pytest.mark.asyncio
async def test_gate_state_survives_core_restart(tmp_path: Path) -> None:
    engine = await create_engine(tmp_path / "restart.db")
    await apply_migrations(engine)
    first_store = InitiativeStore(engine)
    base = _now()
    candidate = await first_store.propose(
        kind="follow_up", reason="重启前", now=base, expires_in=timedelta(hours=2)
    )
    first = await first_store.arbitrate(
        candidate["candidate_id"], arbiter=InitiativeArbiter(), now=base
    )
    # Contrast: the surface really was allowed and recorded before restart,
    # so the cooldown verdict below proves persisted state, not a dead gate.
    assert (first.allowed, first.reason) == (True, "allowed")

    # A fresh Core over the same database keeps the cooldown/budget facts.
    second_store = InitiativeStore(engine)
    too_soon = await second_store.arbitrate(
        candidate["candidate_id"],
        arbiter=InitiativeArbiter(),
        now=base + timedelta(minutes=15),
    )
    assert (too_soon.allowed, too_soon.reason) == (False, "cooldown")
    await dispose_engine(engine)


class _CaptureModel:
    profile_id = "offline-v1"
    supports_tools = False

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        del kwargs
        yield ModelChunk(text="好的。", done=True)


@pytest.mark.asyncio
async def test_user_turn_preempts_pending_initiatives(tmp_path: Path) -> None:
    engine = await create_engine(tmp_path / "runs.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    initiatives = InitiativeStore(engine)
    await initiatives.propose(kind="follow_up", reason="用户开口前")
    controller = RunController(store, _CaptureModel(), _noop_emit, initiatives=initiatives)
    try:
        started = await controller.send(conversation_id=None, text="我先说")
        active = controller._active.get(started["run_id"])
        if active is not None:
            await asyncio.wait_for(active.task, timeout=10)
        assert await initiatives.list_proposed() == []
    finally:
        for run_id in list(controller._active):
            await controller.cancel(run_id)
        await dispose_engine(engine)


async def _noop_emit(_kind: str, _payload: dict) -> None:  # type: ignore[type-arg]
    return None
