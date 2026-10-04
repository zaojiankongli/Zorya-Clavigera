"""B4.7 end to end: she finished something, and the user finds out on C4's terms.

The share path has three separate pieces, each of which could be right while the
chain is broken:

1. the autonomous step completes and becomes a *proposed* candidate;
2. the shell can see it (`initiative.list`);
3. the arbiter decides whether now is the moment (`initiative.arbitrate`).

The previous slices asserted (1) at the service level and took (2)/(3) on faith
from existing code. This file runs all three over the real transport, because
the failure mode that matters here is exactly "each piece works, the chain
doesn't" -- and that is invisible to unit tests of any one part.

The property worth protecting is the one from B4.7: **creating a candidate is not
surfacing it.** Nothing here pops anything open on its own; the user learns about
her work because they asked, and the arbiter still gets a veto.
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
    COMPLETED_STEP_KIND,
    AutonomyPolicy,
    run_autonomous_step,
)
from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import ActivityStepService, StepCoordinator
from sora.application.life import InitiativeArbiter, InitiativeStore
from sora.application.life_loop import run_life_producers
from sora.ipc import CoreContext, create_ipc_app
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine


async def citable_source(engine) -> str:
    """一条真实存在的证据行。步边界现在会核它（审计 F-4）。"""

    from sora.cognition.store import CognitionStore

    return await CognitionStore(engine).append_evidence(
        content="测试用的可引用来源", source="test"
    )

TOKEN = "share-token"
# 06:00 UTC is 14:00 on this machine (UTC+8). The clock is deliberately chosen
# to be daytime *locally*: the arbiter's quiet hours (23:00-07:00) are evaluated
# against the local wall clock, so a UTC-shaped timestamp can silently land
# inside quiet hours and make an autonomy test fail for the right reason at the
# wrong moment. A first version of this file used 21:00 UTC, which is 05:00
# local, and was correctly refused.
BASE = datetime(2026, 10, 4, 6, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "share.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(BASE)


def _policy() -> AutonomyPolicy:
    return AutonomyPolicy(enabled=True, allowed_start_hour=0, allowed_end_hour=23)


async def _seed_one_stalled_step(activity, initiatives, clock) -> dict:
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    await activity.set_next_step(
        str(project["project_id"]),
        text_content="把第二章的结尾改写得更收一点",
        actor="user",
        status="proposed",
        source_evidence_id=await citable_source(activity._engine),  # noqa: SLF001 - test setup
    )
    async with activity._engine.begin() as conn:  # noqa: SLF001 - test setup
        from sqlalchemy import text

        await conn.execute(
            text(
                "UPDATE project_next_steps SET updated_at = :old WHERE project_id = :pid"
            ),
            {
                "old": (clock.now() - timedelta(days=5)).isoformat(),
                "pid": str(project["project_id"]),
            },
        )
    await run_life_producers(
        now=clock.now(), initiatives=initiatives, activity=activity
    )
    return project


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
async def test_the_whole_share_chain_works_over_the_wire(engine, clock) -> None:
    activity = ActivityStore(engine)
    initiatives = InitiativeStore(engine, clock=clock)
    steps = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id="share-runtime",
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(
            request_count=50, input_tokens=90_000, output_tokens=20_000
        ),
        coordinator=StepCoordinator(),
    )
    project = await _seed_one_stalled_step(activity, initiatives, clock)

    # (1) She does the work.
    report = await run_autonomous_step(
        now=clock.now(),
        initiatives=initiatives,
        activity=activity,
        steps=steps,
        policy=_policy(),
    )
    assert report.executed == 1, report.to_dict()

    async def health() -> bool:
        return True

    client = TestClient(
        create_ipc_app(
            CoreContext(
                token=TOKEN,
                data_dir=str(Path(engine.url.database or ".")),
                health_fn=health,
                activity=activity,
                initiatives=initiatives,
                steps=steps,
            )
        )
    )
    with client:
        # (2) The shell can see that something is waiting. Nothing popped.
        listed = _call(client, "initiative.list", {})
        assert listed["type"] == "initiative.state"
        shares = [
            c for c in listed["payload"]["candidates"] if c["kind"] == COMPLETED_STEP_KIND
        ]
        assert len(shares) == 1, "做完的事必须出现在待呈现列表里"
        share = shares[0]
        assert share["payload"]["project_id"] == str(project["project_id"])
        assert share["payload"]["artifact_id"], "分享要能指到具体产物"
        assert share["state"] == "proposed", "呈现是仲裁的事，不是创建的事"

        # (3) The arbiter gets a real veto, and here it allows it.
        decision = _call(
            client, "initiative.arbitrate", {"candidate_id": share["candidate_id"]}
        )
        assert decision["type"] == "initiative.state", decision
        payload = decision["payload"]
        assert payload.get("allowed") is True
        assert payload.get("reason") in {"quiet_hours_ok", "allowed", "ok", None}, payload


@pytest.mark.asyncio
async def test_c4_can_veto_the_share_and_the_user_never_hears_about_it(
    engine, clock
) -> None:
    """The other half of B4.7: "不必弹窗" has to include C4 saying no."""

    activity = ActivityStore(engine)
    initiatives = InitiativeStore(engine, clock=clock)
    steps = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id="share-runtime",
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(
            request_count=50, input_tokens=90_000, output_tokens=20_000
        ),
        coordinator=StepCoordinator(),
    )
    project = await _seed_one_stalled_step(activity, initiatives, clock)
    report = await run_autonomous_step(
        now=clock.now(),
        initiatives=initiatives,
        activity=activity,
        steps=steps,
        policy=_policy(),
    )
    assert report.executed == 1, report.to_dict()
    candidates = await initiatives.list_proposed()
    share = next(c for c in candidates if c["kind"] == COMPLETED_STEP_KIND)

    # An arbiter whose quiet hours cover now, and whose surface budget is spent.
    decision = await initiatives.arbitrate(
        share["candidate_id"],
        arbiter=InitiativeArbiter(quiet_start_hour=0, quiet_end_hour=23, daily_budget=0),
        now=clock.now(),
    )
    assert decision.allowed is False
    assert decision.reason

    # The work still exists -- being quiet about it costs nothing. The step's
    # artifact is on the project regardless of whether anyone was told.
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    assert len(after["versions"]) == 1, "被否决的只是说出来，不是产物本身"
    fresh = await initiatives.list_proposed()
    assert any(c["kind"] == COMPLETED_STEP_KIND for c in fresh), "被否决不等于被丢弃"
