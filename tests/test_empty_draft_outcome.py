"""An empty draft is not a fault, unless the executor said it would be.

§6's `virtual` is 「休息、发呆等叙事状态，不声称外部成果」. Making that
possible required answering a question the code had never asked: what does the
ledger say when a step produces nothing?

It said ``provider_failed``. So "she rested and produced nothing" and "the
model returned nothing" were the same row -- one correct behaviour and one
real fault, indistinguishable. §12's outcome classes then read both as
``no_meaningful_progress``, which is the exact confusion this project keeps
removing elsewhere: "I could not tell" and "nothing was produced" must not be
the same claim.

Two reasons now, chosen by the executor's own declaration rather than by
guessing at the empty string.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.activity import ActivityStore
from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import (
    STEP_REASONS,
    ActivityStepService,
    LocalCurationExecutor,
    StepCommand,
)
from sora.application.activity_outcome import (
    BLOCKED_REASONS,
    classify_attempt,
)
from sora.cognition.store import CognitionStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 13, 4, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "empty.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


async def _kit(engine, clock, executor):  # type: ignore[no-untyped-def]
    activity = ActivityStore(engine)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id="empty-draft",
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(request_count=20, input_tokens=90_000, output_tokens=20_000),
    )
    service.register_executor(executor)
    project = await activity.create_story(title="片段集", owner="shared")
    src = await CognitionStore(engine).append_evidence(content="来源", source="test")
    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind=executor.kind,
            actor="user",
            trigger="manual",
            idempotency_key=f"empty-{executor.kind}-{id(executor)}",
            expected_project_revision=int(project["revision"]),
            input_refs=({"source_id": src, "revision": 1},),
        )
    )
    return snapshot


class _ReturnsNothing(LocalCurationExecutor):
    """An executor that declared it produces no output, and does not."""

    def produces_nothing(self) -> bool:
        return True

    async def run(self, *, command, project):  # type: ignore[no-untyped-def]
        return "   "


class _ReturnsNothingButNot(LocalCurationExecutor):
    """Declared nothing-producing, yet produced something."""

    def produces_nothing(self) -> bool:
        return True

    async def run(self, *, command, project):  # type: ignore[no-untyped-def]
        return "她其实写了点东西。"


class _SilentLocal(LocalCurationExecutor):
    """The default shape: no declaration, empty result."""

    async def run(self, *, command, project):  # type: ignore[no-untyped-def]
        return ""


# --- the core regression ----------------------------------------------------


@pytest.mark.asyncio
async def test_an_empty_draft_is_its_own_reason_not_a_provider_fault(
    engine, clock
) -> None:
    """A model that was asked and returned nothing is a fault -- and says so.

    Before this, the reason was ``provider_failed``, which is the *call
    breaking*. A step whose executor ran fine and returned no content is a
    different claim, and the closed reason set exists precisely so the two can
    be told apart without parsing prose.
    """
    snapshot = await _kit(engine, clock, _SilentLocal())
    assert snapshot.phase == "failed"
    assert snapshot.reason_code == "empty_draft"
    assert snapshot.reason_code != "provider_failed"


@pytest.mark.asyncio
async def test_an_executor_that_declared_no_output_is_not_a_failure(engine, clock) -> None:
    """`virtual`'s prerequisite: resting must not read as breaking."""
    snapshot = await _kit(engine, clock, _ReturnsNothing())
    assert snapshot.reason_code == "no_output_expected"
    assert snapshot.phase == "cancelled", (
        "nothing was owed, so this is the same promise privacy_locked makes: "
        "not attempted, nothing to retry"
    )


@pytest.mark.asyncio
async def test_a_declared_no_output_executor_that_did_output_still_succeeds(
    engine, clock
) -> None:
    """The declaration is about emptiness, not a licence to discard work.

    An executor that says it produces nothing but then produces something is
    an ordinary success -- the flag must not swallow real content.
    """
    snapshot = await _kit(engine, clock, _ReturnsNothingButNot())
    assert snapshot.phase == "succeeded"
    assert snapshot.completed_artifact_id is not None


@pytest.mark.asyncio
async def test_the_default_path_is_unchanged(engine, clock) -> None:
    """Every existing executor keeps the old behaviour."""
    from sora.application.activity_execution import LocalCurationExecutor as _L

    assert _L().produces_nothing() is False


# --- the closed vocabulary --------------------------------------------------


def test_both_reasons_are_in_the_closed_set() -> None:
    assert "empty_draft" in STEP_REASONS
    assert "no_output_expected" in STEP_REASONS


def test_only_one_of_them_is_a_block() -> None:
    """Nothing-owed is a block; a model returning nothing is a fault.

    Putting both in BLOCKED_REASONS would be the easy mistake and would make a
    real fault look like bad luck -- the exact thing this set's comment warns
    about.
    """
    assert "no_output_expected" in BLOCKED_REASONS
    assert "empty_draft" not in BLOCKED_REASONS
    assert "provider_failed" not in BLOCKED_REASONS


# --- §12 reads them differently ---------------------------------------------


@pytest.mark.asyncio
async def test_a_declared_no_output_step_reads_as_a_block_with_the_flag(
    engine, clock
) -> None:
    snapshot = await _kit(engine, clock, _ReturnsNothing())
    async with engine.connect() as conn:
        view = await classify_attempt(conn, attempt_id=str(snapshot.attempt_id))
    assert view["outcome"] == "blocked"
    assert view["expected_no_output"] is True


@pytest.mark.asyncio
async def test_an_empty_draft_reads_as_no_meaningful_progress(engine, clock) -> None:
    snapshot = await _kit(engine, clock, _SilentLocal())
    async with engine.connect() as conn:
        view = await classify_attempt(conn, attempt_id=str(snapshot.attempt_id))
    assert view["outcome"] == "no_meaningful_progress"
    assert view["expected_no_output"] is False


@pytest.mark.asyncio
async def test_the_flag_does_not_leak_onto_other_blocks(engine, clock) -> None:
    """`expected_no_output` is about this reason, not about every block.

    Without this, the new field would quietly relabel every existing blocked
    step as "nothing was owed". A reading step over an empty project is the
    cheapest non-`no_output_expected` block available.
    """
    from sora.application.activity_execution import StepCommand as _Cmd
    from sora.application.activity_model_step import READING_KIND, ModelStepExecutor
    from sora.ports.model import ModelAdapterCapabilities

    class _NeverCalled:
        """A model that must not be reached: the refusal happens before it."""

        capabilities = ModelAdapterCapabilities(
            supports_request_limits=True, reports_usage=True
        )

        def stream(self, **kwargs):  # pragma: no cover - must not run
            raise AssertionError("the reading step must refuse before calling")

    activity = ActivityStore(engine)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id="empty-draft-2",
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(request_count=20, input_tokens=90_000, output_tokens=20_000),
    )
    service.register_executor(ModelStepExecutor(kind=READING_KIND, model=_NeverCalled()))
    project = await activity.create_story(title="没有材料的项目", owner="shared")
    src = await CognitionStore(engine).append_evidence(content="来源", source="test")
    snapshot = await service.execute(
        _Cmd(
            project_id=str(project["project_id"]),
            activity_kind=READING_KIND,
            actor="user",
            trigger="manual",
            idempotency_key="empty-no-material",
            expected_project_revision=int(project["revision"]),
            input_refs=({"source_id": src, "revision": 1},),
        )
    )
    assert snapshot.reason_code == "no_material", "an empty project, not an empty draft"
    async with engine.connect() as conn:
        view = await classify_attempt(conn, attempt_id=str(snapshot.attempt_id))
    assert view["outcome"] == "blocked"
    assert view["expected_no_output"] is False, (
        "a step blocked by missing material still owed its output"
    )
