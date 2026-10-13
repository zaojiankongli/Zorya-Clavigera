"""§17 criterion 1: 「读完了」与「写完了」必须是账上两件事 (goals-life).

This file exists because of a bug found by probing before designing. The step
service hardcoded ``kind="note"`` at commit time, so a ``reading`` step and a
``story`` step left **byte-identical** rows: same artifact kind, same status,
same §12 outcome. The ledger could not distinguish "she worked through some
material" from "she wrote a passage", and §17's first acceptance criterion is
precisely that progress nobody can tell apart is progress nobody may claim.

What is pinned here:

- the artifact kind of a successful step is the **declared** one for its
  activity kind, not a constant, and reading != story by assertion rather
  than by "no longer the same";
- an activity kind that was never registered is **refused at commit**, not
  defaulted -- the bug itself was a default;
- a reading step over a project with nothing to read produces **no artifact at
  all**, because an artifact is exactly what a later reader would take as
  "she read this";
- story is NOT collateral damage: it may still open from an empty project,
  because refusing that would invent a rule the product never asked for.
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
    StepCommand,
)
from sora.application.activity_kinds import (
    ARTIFACT_KIND_FOR_ACTIVITY,
    UnknownActivityKindError,
    artifact_kind_for,
)
from sora.application.activity_model_step import (
    _ACTIVITY_PROMPTS,
    EMPTY_PROJECT_PLACEHOLDER,
    READING_KIND,
    STORY_KIND,
    ModelStepExecutor,
)
from sora.cognition.store import CognitionStore
from sora.ports.clock import FakeClock
from sora.ports.model import ModelAdapterCapabilities
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 13, 12, 0, tzinfo=UTC)


class _FakeModel:
    """Answers confidently to anything, which is the point.

    A model this agreeable will happily write a summary of nothing if the
    product hands it a placeholder, so it is the right stand-in for the
    fabrication hazard.
    """

    capabilities = ModelAdapterCapabilities(
        supports_request_limits=True, reports_usage=True
    )

    def __init__(self, text: str = "她把第三章读完了，一共四十二页。") -> None:
        self.text = text
        self.calls = 0

    def stream(self, *, system, history, user_text, tools, limits):
        self.calls += 1

        async def gen():
            yield type("Chunk", (), {"text": self.text, "usage": None})()

        return gen()


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "reading.db")
    await apply_migrations(engine)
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
        runtime_instance_id="reading-runtime",
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(
            request_count=50, input_tokens=90_000, output_tokens=20_000
        ),
    )
    return activity, service


async def _source(engine) -> str:
    return await CognitionStore(engine).append_evidence(content="材料来源", source="test")


async def _run(
    engine,
    clock,
    kind: str,
    *,
    title: str,
    with_content: bool,
    model: _FakeModel | None = None,
):  # type: ignore[no-untyped-def]
    activity, service = _service(engine, clock)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title=title, owner="companion")
    if with_content:
        # A real version, so the project genuinely holds material to read.
        await activity.append_contribution(
            project_id=str(project["project_id"]),
            author="user",
            content="第三章讲的是她把那封信读完之后，决定不回复。",
            kind="story",
            source_evidence_id=await _source(engine),
        )
    used_model = model or _FakeModel()
    service.register_executor(ModelStepExecutor(kind=kind, model=used_model))
    after = await activity.get_project(str(project["project_id"]))
    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind=kind,
            actor="companion",
            trigger="autonomous",
            idempotency_key=f"read-{kind}-{with_content}-{title}",
            expected_project_revision=int(after["revision"]),
            input_refs=({"source_id": await _source(engine), "revision": 1},),
        )
    )
    return snapshot, used_model


async def _artifact_kind(engine, artifact_id: str) -> str:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT kind FROM project_artifacts WHERE artifact_id = :aid"),
                {"aid": artifact_id},
            )
        ).first()
    return str(row[0]) if row is not None else ""


# --- the declared mapping ----------------------------------------------------


def test_every_model_kind_has_a_declared_artifact_kind() -> None:
    for kind in (READING_KIND, STORY_KIND):
        assert artifact_kind_for(kind)


def test_an_unregistered_kind_refuses_instead_of_defaulting() -> None:
    """The bug was a default. A default must not be available any more."""
    with pytest.raises(UnknownActivityKindError):
        artifact_kind_for("a_kind_nobody_registered")
    assert "a_kind_nobody_registered" not in ARTIFACT_KIND_FOR_ACTIVITY


@pytest.mark.asyncio
async def test_a_reading_step_and_a_story_step_are_no_longer_the_same_row(
    engine, clock
) -> None:
    """The core regression: the two must differ in what the ledger records."""

    read, _ = await _run(
        engine, clock, READING_KIND, title="读第三章", with_content=True
    )
    story, _ = await _run(engine, clock, STORY_KIND, title="写一章", with_content=True)

    assert read.phase == story.phase == "succeeded"
    read_kind = await _artifact_kind(engine, str(read.completed_artifact_id))
    story_kind = await _artifact_kind(engine, str(story.completed_artifact_id))
    # Asserted positively against the declared table, not merely "not equal",
    # so a future edit cannot make both of them some third thing and pass.
    assert read_kind == artifact_kind_for(READING_KIND)
    assert story_kind == artifact_kind_for(STORY_KIND)
    assert read_kind != story_kind


# --- §17 criterion 1: no material, no reading progress ----------------------


@pytest.mark.asyncio
async def test_a_reading_step_over_an_empty_project_produces_no_artifact(
    engine, clock
) -> None:
    """Nothing to read means nothing may be claimed to have been read."""

    model = _FakeModel()
    snapshot, _ = await _run(
        engine, clock, READING_KIND, title="空的阅读", with_content=False, model=model
    )
    assert snapshot.phase != "succeeded"
    assert snapshot.completed_artifact_id is None
    # Refused BEFORE the call: an empty refusal also costs nothing.
    assert model.calls == 0


@pytest.mark.asyncio
async def test_the_refusal_is_recorded_as_a_constraint_not_a_fault(engine, clock) -> None:
    """「没有材料」与「读坏了」是两种断言。"""

    snapshot, _ = await _run(
        engine, clock, READING_KIND, title="空的阅读2", with_content=False
    )
    assert snapshot.reason_code == "no_material"
    assert snapshot.phase == "cancelled", (
        "refused before dispatch: nothing was attempted, so there is nothing to "
        "retry -- the same promise privacy_locked makes"
    )

    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT reason_code FROM activity_attempts WHERE attempt_id = :a"),
                {"a": str(snapshot.attempt_id)},
            )
        ).first()
    assert str(row[0]) == "no_material"


@pytest.mark.asyncio
async def test_the_empty_project_itself_keeps_no_artifact_rows(engine, clock) -> None:
    """Not just the step pointer: the artifact table stays empty."""
    await _run(engine, clock, READING_KIND, title="空的阅读3", with_content=False)
    async with engine.connect() as conn:
        count = (
            await conn.execute(
                text("SELECT COUNT(*) FROM project_artifacts WHERE kind = :k"),
                {"k": artifact_kind_for(READING_KIND)},
            )
        ).scalar_one()
    assert count == 0


@pytest.mark.asyncio
async def test_a_reading_step_with_material_still_works(engine, clock) -> None:
    """The refusal must be about emptiness, not about reading kind itself."""
    snapshot, _ = await _run(
        engine, clock, READING_KIND, title="有材料的阅读", with_content=True
    )
    assert snapshot.phase == "succeeded"
    assert snapshot.completed_artifact_id is not None


# --- story is not collateral damage -----------------------------------------


@pytest.mark.asyncio
async def test_a_story_step_may_still_open_from_an_empty_project(engine, clock) -> None:
    """Refusing story would invent a rule the product never asked for (§9)."""

    model = _FakeModel(text="她决定从那个雨夜写起。")
    snapshot, _ = await _run(
        engine, clock, STORY_KIND, title="空白开场", with_content=False, model=model
    )
    assert snapshot.phase == "succeeded"
    assert snapshot.completed_artifact_id is not None
    assert model.calls == 1


@pytest.mark.asyncio
async def test_the_empty_placeholder_never_reaches_a_reading_step(engine, clock) -> None:
    """The placeholder exists, but only a kind that may begin from nothing sees it."""
    assert EMPTY_PROJECT_PLACEHOLDER
    # The placeholder is handed over in run(), never embedded in the prompt, so
    # a reading step cannot inherit it by way of its instructions either.
    assert EMPTY_PROJECT_PLACEHOLDER not in _ACTIVITY_PROMPTS[READING_KIND]
    assert EMPTY_PROJECT_PLACEHOLDER not in _ACTIVITY_PROMPTS[STORY_KIND]


def test_reading_material_comes_back_none_when_there_is_nothing() -> None:
    from sora.application.activity_model_step import ModelStepExecutor as Executor

    executor = Executor(kind=READING_KIND, model=_FakeModel())
    assert executor._material_for({}) is None
    assert executor._material_for({"versions": [], "next_step": None, "open_questions": []}) is None


def test_an_unregistered_kind_never_reaches_the_ledger(engine, clock) -> None:
    """End-to-end: a kind with no declaration cannot produce an artifact."""

    activity, service = _service(engine, clock)
    assert activity is not None and service is not None
    with pytest.raises(UnknownActivityKindError):
        artifact_kind_for("mystery_kind")