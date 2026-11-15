"""§6: the activity mode is read off the executor, not off a column.

goals-life §6 declares ``mode: virtual / cognitive / tool_backed / shared`` and
§16 lists it as a first-version deliverable. The axis did not exist: no column,
and every ``mode`` in the tree belonged to something else.

The decision under test is that this is a **function**. §6 defines
``cognitive`` as 「实际调用模型才推进」, and whether a step reaches a model is
a property of the executor that runs -- not something a caller asserts. A
column would rot silently the first time an executor changed.

The load-bearing case here is therefore the STRUCTURAL pin: for every
registered executor, the mode this module reports must agree with whether its
``run`` actually reaches a model port, checked through the AST rather than
through a copy of the table. Wire a model into an executor and forget the
table, and this file goes red instead of the read face quietly mislabelling
every step that executor produces.
"""

from __future__ import annotations

import ast
from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.activity_execution import ActivityStepService
from sora.application.activity_kinds import ARTIFACT_KIND_FOR_ACTIVITY
from sora.application.activity_modes import (
    ACTIVITY_MODES,
    MODE_FOR_ACTIVITY,
    MODEL_REACH_MARKERS,
    SUPPORTED_MODES,
    UnknownActivityModeError,
    mode_for,
    mode_for_activity,
)
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 13, 4, 0, tzinfo=UTC)


# --- the closed set ---------------------------------------------------------


def test_the_declared_vocabulary_is_section_6s_four_modes() -> None:
    assert ACTIVITY_MODES == frozenset({"virtual", "cognitive", "tool_backed", "shared"})


def test_all_four_modes_are_decidable_now() -> None:
    """§6's complete vocabulary is derivable, and that is itself pinned.

    `virtual` joined last, read off the executor's own `produces_nothing()`
    declaration (empty-draft + virtual-mode slices). A future value that
    cannot be derived must shrink SUPPORTED_MODES back and say so -- this
    test going red is the moment to have that argument.
    """
    assert SUPPORTED_MODES == ACTIVITY_MODES
    for kind in MODE_FOR_ACTIVITY:
        assert mode_for(kind) in SUPPORTED_MODES


def test_every_declared_activity_kind_has_a_mode() -> None:
    """The two tables describe the same set of kinds.

    `activity_kinds` and `activity_modes` are orthogonal axes over one
    vocabulary; if they drift, a step gets an artifact kind but no mode (or
    the reverse), and the read face shows a half-described row.
    """
    assert set(MODE_FOR_ACTIVITY) == set(ARTIFACT_KIND_FOR_ACTIVITY)




def test_every_activity_kind_maps_to_a_registered_artifact_kind() -> None:
    """规格 §4.1：活动要有真实产物，产物种类必须是登记过的那几种。"""

    from sora.application.shared_project import DEFAULT_PROJECT_ARTIFACT_REGISTRY

    assert set(ARTIFACT_KIND_FOR_ACTIVITY) == {"reading", "story", "memory_curation"}
    for activity_kind, artifact_kind in ARTIFACT_KIND_FOR_ACTIVITY.items():
        assert DEFAULT_PROJECT_ARTIFACT_REGISTRY.contains(artifact_kind), (
            f"{activity_kind} 产出 {artifact_kind}，而它并不在产物种类登记里"
        )


def test_an_unregistered_kind_refuses_instead_of_defaulting() -> None:
    """A default is the lie this module exists to avoid."""
    with pytest.raises(UnknownActivityModeError):
        mode_for("a_kind_nobody_registered")


# --- the structural pin -----------------------------------------------------


def _executor_reaches_model(executor_class: type) -> bool:
    """Does this executor's ``run`` actually reach a model port?

    Read from the AST, not from a copy of the mode table: the point is that
    the two are independent, so a table edit that lies gets caught.
    """
    try:
        source = inspect_source(executor_class)
    except OSError:  # pragma: no cover - source always ships with the package
        pytest.skip(f"no source for {executor_class.__name__}")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == executor_class.__name__:
            for item in node.body:
                if (
                    isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and item.name == "run"
                ):
                    body = ast.get_source_segment(source, item) or ""
                    return any(marker in body for marker in MODEL_REACH_MARKERS)
    pytest.fail(f"{executor_class.__name__}.run not found")


def inspect_source(obj: type) -> str:
    import inspect

    return inspect.getsource(obj)


@pytest.mark.parametrize("kind", sorted(MODE_FOR_ACTIVITY))
def test_the_declared_mode_matches_what_the_executor_actually_does(kind) -> None:
    """The pin: mode is a claim about the code, and the code is checked.

    Someone adding a model to ``LocalCurationExecutor.run`` without touching
    ``MODE_FOR_ACTIVITY`` turns this red -- which is the moment the table
    would otherwise start lying about every step that executor runs.
    """
    from sora.application.activity_execution import (
        LOCAL_CURATION_KIND,
        LocalCurationExecutor,
    )
    from sora.application.activity_model_step import ModelStepExecutor

    executors = {
        LOCAL_CURATION_KIND: LocalCurationExecutor,
        "story": ModelStepExecutor,
        "reading": ModelStepExecutor,
    }
    executor = executors[kind]
    reaches_model = _executor_reaches_model(executor)
    declared = mode_for(kind)

    assert reaches_model == (declared == "cognitive"), (
        f"{kind} -> {declared!r} disagrees with the executor: "
        f"{executor.__name__}.run reaches a model port = {reaches_model}"
    )


# --- the read face ----------------------------------------------------------


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "modes.db")
    applied = await apply_migrations(engine)
    assert "0044_goal_reason" in applied
    yield engine
    await dispose_engine(engine)


@pytest.mark.asyncio
async def test_a_step_row_carries_its_mode(engine) -> None:
    from sora.application.activity import ActivityStore
    from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
    from sora.application.activity_execution import StepCommand
    from sora.cognition.store import CognitionStore

    clock = FakeClock(NOW)
    activity = ActivityStore(engine)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id="modes",
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(request_count=5, input_tokens=9_000, output_tokens=2_000),
    )
    project = await activity.create_story(title="片段集", owner="shared")
    src = await CognitionStore(engine).append_evidence(content="来源", source="test")
    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="memory_curation",
            actor="user",
            trigger="manual",
            idempotency_key="mode-1",
            expected_project_revision=int(project["revision"]),
            input_refs=({"source_id": src, "revision": 1},),
        )
    )
    row = snapshot.to_dict()
    # A SHARED project: §6's `shared` wins, and the how-axis moves to `cost`
    # so nothing is lost by the new value.
    assert row["mode"] == "shared"
    assert row["cost"] == mode_for_activity("memory_curation") == "tool_backed"
    assert row["activity_kind"] == "memory_curation", (
        "the two axes are both present and independent"
    )


@pytest.mark.asyncio
async def test_a_row_of_an_unregistered_kind_reports_no_mode_rather_than_raising(
    engine,
) -> None:
    """A read must not raise on a row it cannot describe.

    The write path refuses an unregistered kind; a read of a row written by an
    older or other build has to answer something. None means "not declared",
    which is different from a wrong answer.
    """
    from sora.application.activity_execution import StepSnapshot

    snapshot = StepSnapshot(
        step_id="s",
        project_id="p",
        activity_kind="a_kind_from_the_future",
        trigger="manual",
        phase="queued",
        reason_code=None,
        attempt_id="a",
        attempt_no=1,
        completed_artifact_id=None,
        project_revision=0,
        created_at=NOW.isoformat(),
        ended_at=None,
        cancelled=False,
    )
    assert snapshot.to_dict()["mode"] is None
    assert snapshot.to_dict()["cost"] is None


def test_the_mode_table_is_not_a_copy_of_the_artifact_table() -> None:
    """The axes are orthogonal, and a merge would hide the difference.

    `memory_curation` and `reading` both produce a `note` artifact, so if
    anyone collapsed the two tables the read face would say the same thing
    about a purely local pass and a model call.
    """
    assert ARTIFACT_KIND_FOR_ACTIVITY["reading"] == (
        ARTIFACT_KIND_FOR_ACTIVITY["memory_curation"]
    ), "these two do share an artifact kind; the test needs updating if that changes"
    assert MODE_FOR_ACTIVITY["reading"] != MODE_FOR_ACTIVITY["memory_curation"], (
        "but they do not share a mode: one calls a model, the other does not"
    )
