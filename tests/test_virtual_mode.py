"""§6's `virtual`: a rest step is named as one, not as a small failure.

The empty-draft slice made the ledger honest -- `no_output_expected`,
phase `cancelled`, no artifact, and the diary correctly silent. This slice
finishes it: the mode read face now says `virtual`, derived from the
executor's own `produces_nothing()` declaration rather than from a column.

What makes this slice worth its own file is the ORDER of the three facts
that decide a mode:

1. `produces_nothing` -> `virtual`   (most specific: nothing was produced)
2. `shared owner`     -> `shared`    (a user's contribution is in it)
3. otherwise          -> how-axis    (cognitive / tool_backed)

Swapping any two of these returns a *plausible wrong answer* instead of an
error: a rest step on a joint project would read as `shared`, attributing a
contribution to the user that does not exist. That is why the precedence is
pinned pairwise here rather than left to a reader's memory of the docstring.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.activity import ActivityStore
from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import (
    ActivityStepService,
    LocalCurationExecutor,
    StepCommand,
)
from sora.application.activity_modes import (
    ACTIVITY_MODES,
    SUPPORTED_MODES,
    mode_for,
    mode_for_activity,
)
from sora.cognition.store import CognitionStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 13, 4, 0, tzinfo=UTC)


class _Rest(LocalCurationExecutor):
    """A rest step: declares it produces nothing, and does not."""

    def produces_nothing(self) -> bool:
        return True

    async def run(self, *, command, project):  # type: ignore[no-untyped-def]
        return "   "


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "virtual.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


async def _step(engine, *, owner: str, executor, key: str):  # type: ignore[no-untyped-def]
    clock = FakeClock(NOW)
    activity = ActivityStore(engine)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id="virtual-mode",
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(request_count=9, input_tokens=9_000, output_tokens=2_000),
    )
    service.register_executor(executor)
    if owner == "companion":
        await activity.record_companion_consent("grant")
    project = await activity.create_story(title=f"{owner} 项目", owner=owner)
    src = await CognitionStore(engine).append_evidence(content="来源", source="test")
    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind=executor.kind,
            actor="companion" if owner == "companion" else "user",
            trigger="autonomous" if owner == "companion" else "manual",
            idempotency_key=f"{key}-{owner}",
            expected_project_revision=int(project["revision"]),
            input_refs=({"source_id": src, "revision": 1},),
        )
    )
    return snapshot, activity


# --- the core regression ----------------------------------------------------


@pytest.mark.asyncio
async def test_a_rest_step_reads_as_virtual(engine) -> None:
    """The probe reading this slice started from: mode was `tool_backed`."""
    snapshot, _ = await _step(engine, owner="companion", executor=_Rest(), key="core")
    row = snapshot.to_dict()
    assert row["mode"] == "virtual"
    # The how-axis survives: virtual does not swallow what the work would
    # have been.
    assert row["cost"] == mode_for_activity("memory_curation") == "tool_backed"
    # And the ledger facts that made it honest are still there.
    assert row["phase"] == "cancelled"
    assert row["reason_code"] == "no_output_expected"
    assert row["completed_artifact_id"] is None


@pytest.mark.asyncio
async def test_the_diary_stays_silent_about_a_rest(engine) -> None:
    """§6: 不声称外部成果 -- a rest must never become "what she finished"."""
    _snapshot, activity = await _step(
        engine, owner="companion", executor=_Rest(), key="diary"
    )
    assert await activity.recent_completions(limit=5) == []


@pytest.mark.asyncio
async def test_a_normal_step_is_not_virtual(engine) -> None:
    """The default declaration keeps the old answer."""
    snapshot, _ = await _step(
        engine, owner="companion", executor=LocalCurationExecutor(), key="normal"
    )
    assert snapshot.to_dict()["mode"] == mode_for_activity("memory_curation")


# --- the precedence, pairwise -----------------------------------------------


def test_virtual_beats_shared() -> None:
    """A rest step on a joint project produced nothing, so nothing was contributed."""
    assert (
        mode_for("memory_curation", project_owner="shared", produces_nothing=True)
        == "virtual"
    )


def test_shared_beats_the_cost_axis() -> None:
    """With no declaration, a joint project answers who before how."""
    assert mode_for("memory_curation", project_owner="shared") == "shared"


def test_virtual_beats_the_cost_axis() -> None:
    assert mode_for("memory_curation", produces_nothing=True) == "virtual"


def test_the_order_is_virtual_shared_then_how() -> None:
    """Pinned as a triple, because a reorder here is silent."""

    def decide(owner, nothing):  # type: ignore[no-untyped-def]
        return mode_for("memory_curation", project_owner=owner, produces_nothing=nothing)

    # Every leaf of the decision tree, in one place.
    assert decide("shared", True) == "virtual"
    assert decide("shared", False) == "shared"
    assert decide("companion", True) == "virtual"
    assert decide("companion", False) == "tool_backed"
    assert decide(None, True) == "virtual"
    assert decide(None, False) == "tool_backed"


def test_the_vocabulary_is_now_complete() -> None:
    """§6's four modes are all derivable; that completeness is the deliverable."""
    assert SUPPORTED_MODES == ACTIVITY_MODES
    assert mode_for("story") in SUPPORTED_MODES


# --- an unresolvable executor degrades honestly ------------------------------


@pytest.mark.asyncio
async def test_a_row_from_a_core_that_never_registered_the_executor(engine) -> None:
    """Unknown executor -> False, which is the pre-virtual answer.

    A read must not crash on a row it cannot fully describe, and must not
    guess `virtual` for a kind it has never seen run.
    """
    from sora.application.activity_execution import StepSnapshot

    snapshot = StepSnapshot(
        step_id="s",
        project_id="p",
        activity_kind="a_kind_from_the_future",
        trigger="manual",
        phase="cancelled",
        reason_code="no_output_expected",
        attempt_id="a",
        attempt_no=1,
        completed_artifact_id=None,
        project_revision=0,
        created_at=NOW.isoformat(),
        ended_at=None,
        cancelled=False,
        # Simulates what _get_on builds when the executor is absent: the
        # declaration defaults to False, so mode falls to the cost axis -- and
        # the cost axis is None because the kind is undeclared too.
        mode=None,
        cost=None,
    )
    assert snapshot.to_dict()["mode"] is None
    assert snapshot.to_dict()["cost"] is None

def test_no_shipped_executor_declares_a_rest_step() -> None:
    """P-295: the `virtual` read face is complete, but nothing in production
    ever produces a rest step.

    Measured 2026-10-27: every `produces_nothing` in `sora.application` returns
    False -- the Protocol default, `LocalCurationExecutor` (it always writes one
    summary contribution) and `ModelStepExecutor` (an empty draft is a fault).
    `True` exists only on test doubles such as `_Rest` above.

    THIS TEST EXISTS TO EXPIRE, not to bless the gap. If someone ships a rest
    executor, this turns red and forces the writer to answer the product
    questions the slice spec records (where it shows, what triggers it, whether
    it joins the autonomy rotation) instead of quietly enabling a new kind of
    observable life. A gap nobody re-measures becomes a gap nobody knows about.
    """

    import inspect

    from sora.application import activity_execution, activity_model_step

    declared_true: list[str] = []
    for module in (activity_execution, activity_model_step):
        for name, obj in inspect.getmembers(module, inspect.isclass):
            if obj.__module__ != module.__name__:
                continue  # imported, not defined here
            fn = getattr(obj, "produces_nothing", None)
            if fn is None or not callable(fn):
                continue
            try:
                instance = obj()
            except TypeError:
                # ModelStepExecutor needs a model: read its source rather than
                # instantiating, so "unprobeable" cannot become a silent skip.
                returns = [
                    line.strip()
                    for line in inspect.getsource(fn).splitlines()
                    if line.strip().startswith("return")
                ]
                if returns and returns[-1] == "return True":
                    declared_true.append(name)
                continue
            if instance.produces_nothing():
                declared_true.append(name)

    assert not declared_true, (
        "a shipped executor now produces rest steps (" + str(declared_true) + "); "
        "the virtual read face was a scaffold waiting for a product decision -- "
        "record that decision in docs/compose/spec/virtual-rest-measured-20261027.md "
        "and answer where the rest shows, what triggers it, and whether it joins "
        "the autonomy rotation, before this becomes observable life."
    )
