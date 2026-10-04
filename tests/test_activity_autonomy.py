"""B4 R4: she may take one step on her own -- and the gates hold.

This is the slice where "the app has a step runtime" becomes "she has something
she is doing", which makes the refusals more important than the success:

- **Off by default.** With the switch off, nothing runs and no provider is
  touched. This is the single most important assertion in the file.
- **The user's turn wins.** A busy flag means no autonomous dispatch at all
  (B4.3), closing the foreground-preemption gap R3 left open.
- **Only her own projects.** A shared project is not hers to advance unprompted
  -- that would be spending the user's project without asking.
- **Only real sources.** A candidate with no evidence is not executable, and a
  due commitment is a promise to the *user*, so it is surfaced rather than
  silently acted on.
- **Deterministic.** The same state yields the same choice; the oldest waiting
  candidate is not starved by newer ones.
- **No implicit retry.** One step per pass, and a failed step stays failed.

The success case also pins the honest ceiling: with no model configured the only
available kind is the local one, so autonomy cannot promise creative work it
cannot perform.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.activity import ActivityStore
from sora.application.activity_autonomy import (
    AutonomyPolicy,
    run_autonomous_step,
)
from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import ActivityStepService
from sora.application.life import InitiativeArbiter, InitiativeStore
from sora.application.life_loop import NEXT_STEP_STALLED_KIND, run_life_producers
from sora.cognition.store import CognitionStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

RUNTIME_ID = "runtime-r4"
# 2026-10-04 14:00 local-safe: tests drive hours through the policy explicitly.
BASE = datetime(2026, 10, 4, 6, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "r4.db")
    applied = await apply_migrations(engine)
    assert "0032_activity_step_runtime" in applied
    yield engine
    await dispose_engine(engine)


def _kit(engine, clock, *, runtime_id: str = RUNTIME_ID):
    activity = ActivityStore(engine)
    initiatives = InitiativeStore(engine, clock=clock)
    steps = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id=runtime_id,
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(request_count=50, input_tokens=90_000, output_tokens=20_000),
    )
    return activity, initiatives, steps


@pytest_asyncio.fixture
async def clock():
    return FakeClock(BASE)


def _policy(**kwargs) -> AutonomyPolicy:
    base = {"enabled": True, "allowed_start_hour": 0, "allowed_end_hour": 23}
    base.update(kwargs)
    return AutonomyPolicy(**base)


async def _seed_stalled_candidate(
    activity, initiatives, clock, *, project_id: str, source: str | None = None
):
    """One stalled next step with evidence -> one executable candidate."""

    if source is None:
        # The step boundary verifies its cited source exists (audit F-4), so a
        # seeded candidate has to point at a real evidence row rather than at a
        # string that merely looks like one.
        source = await CognitionStore(activity._engine).append_evidence(  # noqa: SLF001 - test setup
            content="她想把第二章的结尾改得更收一点", source="test"
        )
    await activity.set_next_step(
        project_id,
        text_content="把第二章的结尾改写得更收一点",
        actor="user",
        status="proposed",
        source_evidence_id=source,
    )
    # Producers read updated_at against an idle threshold, so age the row.
    async with activity._engine.begin() as conn:  # noqa: SLF001 - test setup
        from sqlalchemy import text

        await conn.execute(
            text(
                "UPDATE project_next_steps SET updated_at = :old "
                "WHERE project_id = :pid"
            ),
            {"old": (clock.now() - timedelta(days=5)).isoformat(), "pid": project_id},
        )
    return await run_life_producers(
        now=clock.now(),
        initiatives=initiatives,
        activity=activity,
    )


# --- the gate that matters most ----------------------------------------------


@pytest.mark.asyncio
async def test_with_the_switch_off_nothing_runs(engine, clock) -> None:
    """The default is no. Everything else is decoration without this."""

    activity, initiatives, steps = _kit(engine, clock)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    await _seed_stalled_candidate(
        activity, initiatives, clock, project_id=str(project["project_id"])
    )

    report = await run_autonomous_step(
        now=clock.now(),
        initiatives=initiatives,
        activity=activity,
        steps=steps,
        policy=AutonomyPolicy(enabled=False),
    )
    assert report.executed == 0
    assert report.reason == "disabled"
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None and len(after["versions"]) == 0


@pytest.mark.asyncio
async def test_a_user_turn_outranks_her_task(engine, clock) -> None:
    """B4.3: foreground priority, closing the R3 gap."""

    activity, initiatives, steps = _kit(engine, clock)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    await _seed_stalled_candidate(
        activity, initiatives, clock, project_id=str(project["project_id"])
    )

    report = await run_autonomous_step(
        now=clock.now(),
        initiatives=initiatives,
        activity=activity,
        steps=steps,
        policy=_policy(),
        busy=True,
    )
    assert report.executed == 0
    assert report.reason == "busy"
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None and len(after["versions"]) == 0
    # Not consumed: the next tick re-decides from scratch.
    assert len(await initiatives.list_proposed()) == 1


@pytest.mark.asyncio
async def test_pending_tool_approvals_also_hold_her_back(engine, clock) -> None:
    activity, initiatives, steps = _kit(engine, clock)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    await _seed_stalled_candidate(
        activity, initiatives, clock, project_id=str(project["project_id"])
    )

    report = await run_autonomous_step(
        now=clock.now(),
        initiatives=initiatives,
        activity=activity,
        steps=steps,
        policy=_policy(),
        pending_tools=1,
    )
    assert report.reason == "pending_tools"
    assert report.executed == 0


@pytest.mark.asyncio
async def test_outside_allowed_hours_she_does_not_work(engine, clock) -> None:
    activity, initiatives, steps = _kit(engine, clock)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    await _seed_stalled_candidate(
        activity, initiatives, clock, project_id=str(project["project_id"])
    )

    # A window that excludes the current local hour.
    local_hour = clock.now().astimezone().hour
    report = await run_autonomous_step(
        now=clock.now(),
        initiatives=initiatives,
        activity=activity,
        steps=steps,
        policy=_policy(
            allowed_start_hour=(local_hour + 3) % 24, allowed_end_hour=(local_hour + 4) % 24
        ),
    )
    assert report.reason == "outside_allowed_hours"
    assert report.executed == 0


@pytest.mark.asyncio
async def test_a_sealed_vault_stops_her(engine, clock) -> None:
    activity, initiatives, steps = _kit(engine, clock)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    await _seed_stalled_candidate(
        activity, initiatives, clock, project_id=str(project["project_id"])
    )

    report = await run_autonomous_step(
        now=clock.now(),
        initiatives=initiatives,
        activity=activity,
        steps=steps,
        policy=_policy(),
        vault_open=False,
    )
    assert report.reason == "vault_sealed"
    assert report.executed == 0


# --- what she may act on -----------------------------------------------------


@pytest.mark.asyncio
async def test_a_shared_project_is_not_advanced_unprompted(engine, clock) -> None:
    """Her own work only: a shared project needs the user in the loop."""

    activity, initiatives, steps = _kit(engine, clock)
    project = await activity.create_story(title="共同故事", owner="shared")
    await _seed_stalled_candidate(
        activity, initiatives, clock, project_id=str(project["project_id"])
    )

    report = await run_autonomous_step(
        now=clock.now(),
        initiatives=initiatives,
        activity=activity,
        steps=steps,
        policy=_policy(),
    )
    assert report.executed == 0
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None and len(after["versions"]) == 0


@pytest.mark.asyncio
async def test_without_consent_she_does_not_touch_her_own_project(engine, clock) -> None:
    activity, initiatives, steps = _kit(engine, clock)
    # Grant first: a companion project cannot be created without consent, which
    # is itself the point of the gate. Then revoke, so the project exists but
    # the pen is down.
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    await _seed_stalled_candidate(
        activity, initiatives, clock, project_id=str(project["project_id"])
    )
    await activity.record_companion_consent("revoke")

    report = await run_autonomous_step(
        now=clock.now(),
        initiatives=initiatives,
        activity=activity,
        steps=steps,
        policy=_policy(),
        consent_granted=False,
    )
    assert report.reason == "consent_required"
    assert report.executed == 0


@pytest.mark.asyncio
async def test_a_due_commitment_is_surfaced_not_silently_executed(engine, clock) -> None:
    """A promise to the user is not a unit of her own work."""

    activity, initiatives, steps = _kit(engine, clock)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    # A due-intention candidate, not a stalled next step.
    await initiatives.propose(
        kind="intention_due",
        reason="到期的约定",
        payload={
            "intention_id": "i1",
            "cue": "晚安",
            "action": "提醒",
            "due_at": "2026-10-01T20:00:00+00:00",
        },
        source_evidence_id="evidence-9",
        now=clock.now(),
        expires_in=timedelta(days=1),
    )
    report = await run_autonomous_step(
        now=clock.now(),
        initiatives=initiatives,
        activity=activity,
        steps=steps,
        policy=_policy(),
    )
    assert report.executed == 0
    assert report.reason == "arbiter_denied"
    assert any("not_executable" in d for d in report.denied)
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None and len(after["versions"]) == 0


@pytest.mark.asyncio
async def test_a_candidate_without_evidence_is_not_executable(engine, clock) -> None:
    """No lineage, no autonomous action (A1's boundary)."""

    activity, initiatives, steps = _kit(engine, clock)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    await initiatives.propose(
        kind=NEXT_STEP_STALLED_KIND,
        reason="停滞的下一步",
        payload={"project_id": str(project["project_id"]), "next_step_id": "n1", "text": "继续"},
        source_evidence_id=None,
        now=clock.now(),
        expires_in=timedelta(days=1),
    )
    report = await run_autonomous_step(
        now=clock.now(),
        initiatives=initiatives,
        activity=activity,
        steps=steps,
        policy=_policy(),
    )
    assert report.executed == 0
    assert any("no_source" in d for d in report.denied)


# --- the success path --------------------------------------------------------


@pytest.mark.asyncio
async def test_one_enabled_step_runs_and_is_traceable_to_its_proposal(
    engine, clock
) -> None:
    """The honest success: a real artifact, and an answer to 'why this?'."""

    activity, initiatives, steps = _kit(engine, clock)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    await activity.append_contribution(
        project_id=str(project["project_id"]), author="user", content="第一章的开头。"
    )
    producer_report = await _seed_stalled_candidate(
        activity, initiatives, clock, project_id=str(project["project_id"])
    )
    assert producer_report.proposed == 1

    report = await run_autonomous_step(
        now=clock.now(),
        initiatives=initiatives,
        activity=activity,
        steps=steps,
        policy=_policy(),
    )
    assert report.executed == 1
    assert report.step_id is not None
    assert report.candidate_id is not None

    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    assert len(after["versions"]) == 2, "一个真实产物被提交"

    # The step records which proposal it came from, so the reason is answerable
    # from the step row itself rather than reconstructed from a log.
    from sqlalchemy import text

    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT proposal_id, trigger, actor, activity_kind FROM activity_steps "
                    "WHERE step_id = :sid"
                ),
                {"sid": report.step_id},
            )
        ).first()
    assert row is not None
    assert str(row[0]) == report.candidate_id
    assert row[1] == "autonomous"
    assert row[2] == "companion"
    # With no Provider configured, only the local kind exists -- autonomy must
    # not promise creative work it cannot perform.
    assert row[3] == "memory_curation"


@pytest.mark.asyncio
async def test_repeat_passes_do_not_execute_the_same_proposal_twice(
    engine, clock
) -> None:
    """Deterministic idempotency: the tick may fire again, the work must not."""

    activity, initiatives, steps = _kit(engine, clock)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    await _seed_stalled_candidate(
        activity, initiatives, clock, project_id=str(project["project_id"])
    )

    first = await run_autonomous_step(
        now=clock.now(), initiatives=initiatives, activity=activity, steps=steps, policy=_policy()
    )
    assert first.executed == 1
    # A second tick with the same state: the proposal was consumed.
    second = await run_autonomous_step(
        now=clock.now(), initiatives=initiatives, activity=activity, steps=steps, policy=_policy()
    )
    assert second.executed == 0
    assert second.reason in {"no_candidate", "arbiter_denied"}
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None and len(after["versions"]) == 1


@pytest.mark.asyncio
async def test_one_step_per_pass_even_with_several_candidates(engine, clock) -> None:
    """B4.2: pick one, not all. Not a batch job."""

    activity, initiatives, steps = _kit(engine, clock)
    await activity.record_companion_consent("grant")
    for index in range(3):
        project = await activity.create_story(title=f"她的小说{index}", owner="companion")
        await _seed_stalled_candidate(
            activity, initiatives, clock, project_id=str(project["project_id"])
        )
    assert len(await initiatives.list_proposed()) == 3

    report = await run_autonomous_step(
        now=clock.now(), initiatives=initiatives, activity=activity, steps=steps, policy=_policy()
    )
    assert report.executed == 1
    # One work candidate consumed; the two untouched ones remain, plus the
    # share offer for what she just finished (which is not executable).
    remaining = await initiatives.list_proposed()
    work_left = [c for c in remaining if c["kind"] == NEXT_STEP_STALLED_KIND]
    assert len(work_left) == 2


@pytest.mark.asyncio
async def test_a_finished_step_is_offered_to_c4_not_shown(engine, clock) -> None:
    """B4.7: creating a candidate is not surfacing it.

    The finished work becomes a candidate carrying its own reason, cost and
    result reference; C4's arbiter still decides when the user hears about it.
    A step that wrote straight into the conversation would be an interruption
    every single time, which is the failure the design names.
    """

    activity, initiatives, steps = _kit(engine, clock)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    cited = await CognitionStore(engine).append_evidence(
        content="她说过想把结尾收一收", source="test"
    )
    await _seed_stalled_candidate(
        activity, initiatives, clock, project_id=str(project["project_id"]), source=cited
    )

    report = await run_autonomous_step(
        now=clock.now(), initiatives=initiatives, activity=activity, steps=steps, policy=_policy()
    )
    assert report.executed == 1

    from sora.application.activity_autonomy import COMPLETED_STEP_KIND

    remaining = await initiatives.list_proposed()
    shares = [c for c in remaining if c["kind"] == COMPLETED_STEP_KIND]
    assert len(shares) == 1
    share = shares[0]
    assert share["payload"]["step_id"] == report.step_id
    assert share["payload"]["artifact_id"]
    assert share["payload"]["project_id"] == str(project["project_id"])
    # 来源一路传下来：候选上挂的就是这一步引用的那条证据。
    assert share["source_evidence_id"] == cited, "分享也要有来源"
    # Proposed, not surfaced: only C4 can move it to the user's attention.
    assert share["state"] == "proposed"
    assert share["payload"].get("surfaced_at") is None

    # And it is inert as work: the next pass will not try to execute it.
    second = await run_autonomous_step(
        now=clock.now(), initiatives=initiatives, activity=activity, steps=steps, policy=_policy()
    )
    assert second.executed == 0
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None and len(after["versions"]) == 1, "分享候选不会再触发一次执行"


@pytest.mark.asyncio
async def test_a_failed_step_is_not_offered_for_sharing(engine, clock) -> None:
    """Nothing to share: an empty draft is not news."""

    from sora.application.activity_autonomy import COMPLETED_STEP_KIND
    from sora.application.activity_execution import LocalCurationExecutor

    class Broken(LocalCurationExecutor):
        async def run(self, *, command, project):  # type: ignore[no-untyped-def]
            raise RuntimeError("nope")

    activity, initiatives, steps = _kit(engine, clock)
    steps.register_executor(Broken())
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    await _seed_stalled_candidate(
        activity, initiatives, clock, project_id=str(project["project_id"])
    )

    report = await run_autonomous_step(
        now=clock.now(), initiatives=initiatives, activity=activity, steps=steps, policy=_policy()
    )
    assert report.executed == 0
    remaining = await initiatives.list_proposed()
    assert not [c for c in remaining if c["kind"] == COMPLETED_STEP_KIND]


@pytest.mark.asyncio
async def test_the_oldest_waiting_candidate_is_not_starved(engine, clock) -> None:
    """Deterministic order: same state, same choice, no starvation.

    Two projects, because ``set_next_step`` cancels the previous next step -- a
    project has at most one live next step, so "which has waited longer" is
    only meaningful across projects.
    """

    activity, initiatives, steps = _kit(engine, clock)
    await activity.record_companion_consent("grant")
    from sqlalchemy import text

    async def _make(title: str, text_content: str, age_days: int) -> str:
        # A fresh evidence row per candidate: the step boundary checks that the
        # cited source exists (audit F-4), and the assertion below needs to tell
        # the two candidates' sources apart.
        evidence = await CognitionStore(engine).append_evidence(
            content=text_content, source="test"
        )
        project = await activity.create_story(title=title, owner="companion")
        await activity.set_next_step(
            str(project["project_id"]),
            text_content=text_content,
            actor="user",
            status="proposed",
            source_evidence_id=evidence,
        )
        async with activity._engine.begin() as conn:  # noqa: SLF001 - test setup
            await conn.execute(
                text(
                    "UPDATE project_next_steps SET updated_at = :old "
                    "WHERE project_id = :pid"
                ),
                {
                    "old": (clock.now() - timedelta(days=age_days)).isoformat(),
                    "pid": str(project["project_id"]),
                },
            )
        return evidence

    # 甲 has waited 9 days and is proposed in the FIRST pass; 乙 has waited 4
    # days and only becomes visible in the second pass.
    oldest_source = await _make("甲篇小说", "甲：先改结尾", 9)
    await run_life_producers(now=clock.now(), initiatives=initiatives, activity=activity)
    clock.advance(days=1)
    await _make("乙篇小说", "乙：再补一段", 4)
    await run_life_producers(now=clock.now(), initiatives=initiatives, activity=activity)
    assert len(await initiatives.list_proposed()) == 2

    report = await run_autonomous_step(
        now=clock.now(), initiatives=initiatives, activity=activity, steps=steps, policy=_policy()
    )
    assert report.executed == 1
    # The candidate proposed first (the longer-waiting one) won.
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT input_refs_json FROM activity_steps WHERE step_id = :sid"),
                {"sid": report.step_id},
            )
        ).scalar_one()
    assert oldest_source in str(row), "等待更久的候选不应被新来的挤掉"


# --- no implicit retry -------------------------------------------------------


@pytest.mark.asyncio
async def test_a_failed_autonomous_step_is_not_retried_by_the_next_tick(
    engine, clock
) -> None:
    """B4.5 / §12 R4: retries are explicit and cost budget."""

    from sora.application.activity_execution import LocalCurationExecutor

    class Broken(LocalCurationExecutor):
        async def run(self, *, command, project):  # type: ignore[no-untyped-def]
            raise RuntimeError("provider exploded")

    activity, initiatives, steps = _kit(engine, clock)
    steps.register_executor(Broken())
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    await _seed_stalled_candidate(
        activity, initiatives, clock, project_id=str(project["project_id"])
    )

    first = await run_autonomous_step(
        now=clock.now(), initiatives=initiatives, activity=activity, steps=steps, policy=_policy()
    )
    assert first.executed == 0
    assert first.reason == "executed", "尝试过了但没有成功产物"
    second = await run_autonomous_step(
        now=clock.now(), initiatives=initiatives, activity=activity, steps=steps, policy=_policy()
    )
    assert second.executed == 0
    assert second.reason in {"no_candidate", "arbiter_denied"}, "失败不自动重来"
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None and len(after["versions"]) == 0


@pytest.mark.asyncio
async def test_the_arbiter_still_holds_quiet_hours_and_budget(engine, clock) -> None:
    """C4 is not bypassed: autonomy inherits the surface gate."""

    activity, initiatives, steps = _kit(engine, clock)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    await _seed_stalled_candidate(
        activity, initiatives, clock, project_id=str(project["project_id"])
    )

    # An arbiter with everything denied.
    report = await run_autonomous_step(
        now=clock.now(),
        initiatives=initiatives,
        activity=activity,
        steps=steps,
        policy=_policy(),
        arbiter=InitiativeArbiter(quiet_start_hour=0, quiet_end_hour=23, daily_budget=0),
    )
    assert report.executed == 0
    assert report.reason == "arbiter_denied"
    assert report.denied
