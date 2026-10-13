"""§12 activity outcome classification (goals-life §12).

The point of this file is that the classification is a **read over facts the
executor already wrote**. So the tests drive real steps through the real
service -- success, failure, cancellation, interruption -- and then read the
class back, rather than hand-writing rows that could drift from what the
executor actually produces.

What is pinned here:

- every terminal phase yields exactly one class, and the class is always a
  member of §12's closed set (never ``None``, never a bare fallback string);
- ``blocked`` means "an external constraint stopped this", while a real fault
  (``provider_failed``) does NOT get to hide behind it;
- the read is a **pure read**: the ledger is byte-identical before and after;
- a read that cannot tell (missing attempt, still-running attempt) raises
  rather than inventing a class -- "I could not tell" and "nothing was
  produced" are different claims and only one of them is true when unknown.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.activity import ActivityStore
from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import (
    ActivityStepService,
    LocalCurationExecutor,
    StepCommand,
)
from sora.application.activity_outcome import (
    BLOCKED_REASONS,
    OUTCOME_KINDS,
    PENDING_CONSUMER_KINDS,
    UNCLASSIFIED_SUPPORTED,
    UNLINKED_KINDS,
    classify_attempt,
)
from sora.cognition.store import CognitionStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 13, 12, 0, tzinfo=UTC)
RUNTIME_ID = "runtime-outcome"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "outcome.db")
    applied = await apply_migrations(engine)
    assert "0032_activity_step_runtime" in applied
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


def _service(engine, clock) -> tuple[ActivityStore, ActivityStepService]:
    activity = ActivityStore(engine)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id=RUNTIME_ID,
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(
            request_count=50, input_tokens=90_000, output_tokens=20_000
        ),
    )
    return activity, service


class _Flaky(LocalCurationExecutor):
    """Fails a fixed number of times, then succeeds."""

    kind = "memory_curation"

    def __init__(self, *, fail_times: int) -> None:
        super().__init__()
        self.remaining = fail_times
        self.runs = 0

    async def run(self, *, command, project):  # type: ignore[no-untyped-def]
        self.runs += 1
        if self.remaining > 0:
            self.remaining -= 1
            raise RuntimeError("transient failure")
        return "她终于把那段情节补完了。"


async def _source(engine) -> str:
    return await CognitionStore(engine).append_evidence(
        content="测试用的可引用来源", source="test"
    )


async def _run_step(engine, clock, *, fail_times: int = 0):  # type: ignore[no-untyped-def]
    activity, service = _service(engine, clock)
    project = await activity.create_story(title="片段集", owner="shared")
    executor = _Flaky(fail_times=fail_times)
    service.register_executor(executor)
    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="memory_curation",
            actor="user",
            trigger="manual",
            idempotency_key=f"outcome-{fail_times}-{executor.runs}",
            expected_project_revision=int(project["revision"]),
            input_refs=({"source_id": await _source(engine), "revision": 1},),
        )
    )
    return activity, service, project, snapshot


async def _classify(engine, attempt_id: str):  # type: ignore[no-untyped-def]
    async with engine.connect() as conn:
        return await classify_attempt(conn, attempt_id=attempt_id)


async def _force_terminal(engine, *, attempt_id: str, phase: str, reason: str | None) -> None:
    """Move one attempt to a terminal phase the natural path would not reach.

    The executor can produce some of these (failed, cancelled) but not all of
    them on demand (e.g. an interrupted attempt for a specific reason), and the
    classification must hold for every terminal phase the schema allows --
    including ones no current caller happens to generate.
    """
    async with engine.begin() as conn:
        await conn.execute(text("BEGIN IMMEDIATE"))
        await conn.execute(
            text(
                "UPDATE activity_attempts SET phase = :phase, reason_code = :reason "
                "WHERE attempt_id = :aid"
            ),
            {"phase": phase, "reason": reason, "aid": attempt_id},
        )


# --- the closed set ----------------------------------------------------------


def test_outcome_kinds_is_exactly_the_seven_of_section_12() -> None:
    assert OUTCOME_KINDS == frozenset(
        {
            "artifact_created",
            "knowledge_candidate",
            "question_opened",
            "goal_progress",
            "goal_completed",
            "blocked",
            "no_meaningful_progress",
        }
    )
    # The spec's taxonomy is declared whole; coverage is reported separately
    # instead of by quietly shrinking the contract. Two reasons for not being
    # decidable yet are tracked separately -- see test_outcome_decidability.py
    # for why "needs a bridge" is not "needs a consumer".
    assert UNLINKED_KINDS | PENDING_CONSUMER_KINDS | UNCLASSIFIED_SUPPORTED == OUTCOME_KINDS
    assert not (UNLINKED_KINDS & UNCLASSIFIED_SUPPORTED)
    assert not (PENDING_CONSUMER_KINDS & UNCLASSIFIED_SUPPORTED)


@pytest.mark.asyncio
async def test_a_success_carries_an_artifact_and_says_so(engine, clock) -> None:
    _activity, _service_, _project, snapshot = await _run_step(engine, clock)
    assert snapshot.phase == "succeeded"
    view = await _classify(engine, str(snapshot.attempt_id))
    assert view["outcome"] == "artifact_created"
    # The class is backed by the artifact the executor wrote, not by a guess.
    assert view["result_ref"] == snapshot.completed_artifact_id
    assert view["artifact_id"] == snapshot.completed_artifact_id


@pytest.mark.asyncio
async def test_a_fault_is_not_disguised_as_an_external_block(engine, clock) -> None:
    """provider_failed means it did not work -- not that something blocked it.

    If a real fault could hide behind ``blocked``, the ledger would say "bad
    luck" when it should say "this is broken", and nothing would ever fix it.
    """
    _activity, _service_, _project, snapshot = await _run_step(engine, clock, fail_times=1)
    assert snapshot.phase == "failed"
    assert snapshot.reason_code == "provider_failed"
    view = await _classify(engine, str(snapshot.attempt_id))
    assert view["outcome"] == "no_meaningful_progress"
    assert "provider_failed" not in BLOCKED_REASONS


@pytest.mark.asyncio
async def test_a_failure_still_has_a_name_rather_than_none(engine, clock) -> None:
    """§17: a failed goal records a reason instead of faking success."""
    _activity, _service_, _project, snapshot = await _run_step(engine, clock, fail_times=1)
    view = await _classify(engine, str(snapshot.attempt_id))
    assert view["outcome"] is not None
    assert view["outcome"] in OUTCOME_KINDS


@pytest.mark.parametrize(
    "phase",
    ["succeeded", "failed", "cancelled", "interrupted"],
)
@pytest.mark.asyncio
async def test_every_terminal_phase_yields_exactly_one_class(engine, clock, phase) -> None:
    _activity, _service_, _project, snapshot = await _run_step(engine, clock)
    await _force_terminal(
        engine, attempt_id=str(snapshot.attempt_id), phase=phase, reason="deadline_exceeded"
    )
    view = await _classify(engine, str(snapshot.attempt_id))
    assert view["phase"] == phase
    assert view["outcome"] in OUTCOME_KINDS
    assert view["outcome"] not in PENDING_CONSUMER_KINDS


@pytest.mark.parametrize("reason", sorted(BLOCKED_REASONS))
@pytest.mark.asyncio
async def test_every_external_constraint_reason_is_blocked(engine, clock, reason) -> None:
    _activity, _service_, _project, snapshot = await _run_step(engine, clock)
    await _force_terminal(
        engine, attempt_id=str(snapshot.attempt_id), phase="cancelled", reason=reason
    )
    view = await _classify(engine, str(snapshot.attempt_id))
    assert view["outcome"] == "blocked"
    assert view["reason_code"] == reason


@pytest.mark.asyncio
async def test_a_success_without_an_artifact_is_not_claimed_as_one(engine, clock) -> None:
    """The flattering class requires the artifact to actually exist.

    INV-01 says succeeded implies a real artifact. If the two ever disagree,
    saying ``artifact_created`` would be asserting something false.
    """
    _activity, _service_, _project, snapshot = await _run_step(engine, clock)
    async with engine.begin() as conn:
        await conn.execute(text("BEGIN IMMEDIATE"))
        await conn.execute(
            text("UPDATE activity_attempts SET result_ref = NULL WHERE attempt_id = :aid"),
            {"aid": str(snapshot.attempt_id)},
        )
    view = await _classify(engine, str(snapshot.attempt_id))
    assert view["outcome"] == "no_meaningful_progress"
    assert view["result_ref"] is None


# --- the read must not write -------------------------------------------------


@pytest.mark.asyncio
async def test_classification_is_a_pure_read(engine, clock) -> None:
    """Three tables, byte-identical before and after the classification."""
    _activity, _service_, _project, snapshot = await _run_step(engine, clock)

    async def snapshot_ledger() -> list[tuple]:
        async with engine.connect() as conn:
            out: list[tuple] = []
            for table in ("activity_attempts", "activity_steps", "project_artifacts"):
                rows = (await conn.execute(text(f"SELECT * FROM {table} ORDER BY 1"))).all()
                out.extend(tuple(str(c) for c in row) for row in rows)
            return out

    before = await snapshot_ledger()
    await _classify(engine, str(snapshot.attempt_id))
    after = await snapshot_ledger()
    assert before == after


# --- unknown must not be dressed up as "nothing happened" -------------------


@pytest.mark.asyncio
async def test_an_unknown_attempt_raises_rather_than_inventing_a_class(engine) -> None:
    with pytest.raises(LookupError):
        await _classify(engine, "no-such-attempt")


@pytest.mark.asyncio
async def test_an_unfinished_attempt_raises_rather_than_inventing_a_class(
    engine, clock
) -> None:
    _activity, _service_, _project, snapshot = await _run_step(engine, clock)
    await _force_terminal(
        engine, attempt_id=str(snapshot.attempt_id), phase="dispatched", reason=None
    )
    with pytest.raises(LookupError):
        await _classify(engine, str(snapshot.attempt_id))


# --- negative controls --------------------------------------------------------


def test_removing_a_blocked_reason_would_break_the_blocked_case() -> None:
    """The blocked set is load-bearing, not decorative.

    If this assertion ever fails, the reason really did stop being classified
    as blocked and the parameterized case above is no longer testing it.
    """
    assert "budget_exhausted" in BLOCKED_REASONS
    assert "consent_required" in BLOCKED_REASONS
    assert "privacy_locked" in BLOCKED_REASONS


@pytest.mark.asyncio
async def test_the_read_face_reports_its_own_coverage(engine, clock) -> None:
    """A caller must be able to tell "nothing produced" from "cannot say yet"."""
    _activity, _service_, _project, snapshot = await _run_step(engine, clock)
    view = await _classify(engine, str(snapshot.attempt_id))
    assert view["supported"] == sorted(UNCLASSIFIED_SUPPORTED)
    assert view["pending_consumer"] == sorted(PENDING_CONSUMER_KINDS)
    assert view["unlinked"] == sorted(UNLINKED_KINDS)
    assert view["outcome"] not in view["pending_consumer"]
    assert view["outcome"] not in view["unlinked"]