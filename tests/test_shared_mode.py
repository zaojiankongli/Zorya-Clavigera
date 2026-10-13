"""§6's `shared` mode: a joint project is a fact, not a label.

goals-life §6 defines ``shared`` as 「等待或包含用户贡献」. The previous
slice left it unreturned on the grounds that only the *next_step* side of
"waiting" existed. That was half right: the "containing the user's
contribution" half is an activity, and it already has a derivable fact --
``shared_projects.owner``, reachable from the step's ``project_id``.

A probe found the cost: a step on a shared project, started by the user,
reported ``mode == 'tool_backed'``.

The subtlety this file exists for is that the four §6 values are not four
alternatives. ``cognitive``/``tool_backed`` answer HOW; ``shared`` answers
WHO. A joint-project step that calls a model is both, so the read face
publishes ``mode`` beside ``cost`` and the new value must never have
swallowed the old one.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.activity import ActivityStore
from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import ActivityStepService, StepCommand
from sora.application.activity_modes import (
    ACTIVITY_MODES,
    MODE_FOR_ACTIVITY,
    SHARED_PROJECT_OWNER,
    SUPPORTED_MODES,
    mode_for,
    mode_for_activity,
)
from sora.cognition.store import CognitionStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 13, 4, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "shared.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


async def _step(engine, *, owner: str, kind: str = "memory_curation", key: str = "k"):  # type: ignore[no-untyped-def]
    clock = FakeClock(NOW)
    activity = ActivityStore(engine)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id="shared-mode",
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(request_count=9, input_tokens=9_000, output_tokens=2_000),
    )
    if owner == "companion":
        await activity.record_companion_consent("grant")
    project = await activity.create_story(title=f"{owner} 项目", owner=owner)
    src = await CognitionStore(engine).append_evidence(content="来源", source="test")
    return await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind=kind,
            actor="user",
            trigger="manual",
            idempotency_key=f"{key}-{owner}",
            expected_project_revision=int(project["revision"]),
            input_refs=({"source_id": src, "revision": 1},),
        )
    )


# --- the core regression ----------------------------------------------------


@pytest.mark.asyncio
async def test_a_joint_project_step_reports_shared(engine) -> None:
    """The probe reading, turned into a regression.

    Before: a step on a shared project, started by the user, reported
    `tool_backed` and nothing said a user's contribution was in it.
    """
    snapshot = await _step(engine, owner="shared", key="core")
    assert snapshot.mode == "shared"
    assert snapshot.to_dict()["mode"] == "shared"


@pytest.mark.asyncio
async def test_her_own_project_is_unaffected(engine) -> None:
    """companion-owned work keeps the how-axis answer."""
    snapshot = await _step(engine, owner="companion", key="comp")
    assert snapshot.mode == mode_for_activity("memory_curation") == "tool_backed"


# --- the two axes must both survive -----------------------------------------


@pytest.mark.asyncio
async def test_adding_shared_did_not_swallow_the_cost_axis(engine) -> None:
    """`shared` is who; `cost` is how. Both are present on the same row.

    This is the assertion that would have caught a lazier implementation --
    making `shared` the mode for every joint step and dropping the model/local
    distinction, which is information the diary needs just as much.

    The local curator is used because it is registered without a Provider; the
    model-backed kinds are covered by ``test_mode_for_takes_owner_and_cost_
    does_not`` at the function level, where no executor has to exist.
    """
    snapshot = await _step(engine, owner="shared", kind="memory_curation", key="orth")
    row = snapshot.to_dict()
    assert row["mode"] == "shared", "who took part"
    assert row["cost"] == mode_for_activity("memory_curation") == "tool_backed"
    # The how-axis is declared per kind, and the project's owner did not
    # rewrite it.
    assert MODE_FOR_ACTIVITY["memory_curation"] == "tool_backed"
    assert MODE_FOR_ACTIVITY["story"] == "cognitive"


def test_mode_for_takes_owner_and_cost_does_not() -> None:
    """The two functions are separated on purpose, and the split is visible."""
    from sora.application.activity_modes import UnknownActivityModeError

    assert mode_for("story", project_owner=SHARED_PROJECT_OWNER) == "shared"
    assert mode_for("story") == "cognitive"
    # An unresolvable owner falls back to the how-axis rather than guessing.
    assert mode_for("story", project_owner=None) == "cognitive"
    # An unregistered kind refuses EVEN when the owner already decided the
    # answer: short-circuiting on `shared` would let it read as an ordinary
    # joint step, which is the same silent default this module exists to
    # refuse, just with a friendlier-looking value.
    with pytest.raises(UnknownActivityModeError):
        mode_for("a_kind_nobody_registered", project_owner=SHARED_PROJECT_OWNER)


# --- the vocabulary ---------------------------------------------------------


def test_the_vocabulary_is_complete() -> None:
    """§6's four modes are all decidable (virtual joined in a later slice)."""
    assert ACTIVITY_MODES == frozenset({"virtual", "cognitive", "tool_backed", "shared"})
    assert SUPPORTED_MODES == ACTIVITY_MODES
    assert mode_for("story") in SUPPORTED_MODES


def test_every_mode_value_is_derived_not_stored() -> None:
    """A joint project decides `shared`; nothing writes it down.

    The column that this axis would need is the one thing this module refuses
    to add, for the reason the previous slice gave: a stored mode keeps
    claiming what the code stopped being.
    """
    assert SHARED_PROJECT_OWNER == "shared"
    assert "shared" not in MODE_FOR_ACTIVITY.values(), (
        "`shared` is a property of the project, not of the executor; keeping "
        "it out of the kind table is what stops the two being confused"
    )
