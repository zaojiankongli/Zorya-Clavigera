"""§12: which outcome classes are undecidable, and WHY (goals-life).

The first outcome slice put four of §12's seven classes in one frozenset and
described all four as "waiting for a downstream consumer". A probe against a
freshly migrated database showed that is only true of one of them.

Two different "not yet", previously one bucket:

- ``PENDING_CONSUMER_KINDS`` -- the wire exists, only the extractor is
  missing. Connecting it is the whole remaining job.
- ``UNLINKED_KINDS`` -- ``activity_steps`` carries no ``goal_id`` and no
  question reference, so no consumer could decide these even if one existed.
  A bridge has to be built first.

Everything here reads the REAL migrated schema rather than a constant, because
the claim being made is about the database, not about the Python module. A
test that asserted "the constant does not contain the string 'goal_id'" would
stay green through a schema change that invalidated the whole reason.

One test here is written to go RED the moment someone correctly wires
``life_activities`` up. That is deliberate: it means the day the bridge is
built, somebody updates this file on purpose, instead of a stale "still
missing" claim sitting green forever.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from sora.application.activity_outcome import (
    OUTCOME_KINDS,
    PENDING_CONSUMER_KINDS,
    UNCLASSIFIED_SUPPORTED,
    UNLINKED_KINDS,
)
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "decidability.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


async def _columns(engine, table: str) -> set[str]:  # type: ignore[no-untyped-def]
    async with engine.connect() as conn:
        rows = (await conn.execute(text(f"PRAGMA table_info({table})"))).all()
    return {str(r[1]) for r in rows}


# --- the split itself --------------------------------------------------------


def test_the_two_buckets_are_disjoint_and_still_cover_the_same_gap() -> None:
    """Splitting must not quietly change the scope of what is undecided."""
    assert not (UNLINKED_KINDS & PENDING_CONSUMER_KINDS), (
        "a class cannot be both 'needs a bridge' and 'needs a consumer'"
    )
    assert UNLINKED_KINDS | PENDING_CONSUMER_KINDS | UNCLASSIFIED_SUPPORTED == OUTCOME_KINDS
    assert UNCLASSIFIED_SUPPORTED & (UNLINKED_KINDS | PENDING_CONSUMER_KINDS) == set()
    # The three goal/question classes are the unlinked ones, and exactly those.
    assert UNLINKED_KINDS == {"question_opened", "goal_progress", "goal_completed"}
    assert PENDING_CONSUMER_KINDS == {"knowledge_candidate"}


# --- the claim is about the SCHEMA ------------------------------------------


@pytest.mark.asyncio
async def test_an_activity_step_carries_no_goal_or_question_link(engine) -> None:
    """The whole reason three classes are undecided, asserted on the real schema."""
    cols = await _columns(engine, "activity_steps")
    assert "goal_id" not in cols, (
        "activity_steps now carries a goal link -- UNLINKED_KINDS is out of "
        "date and this file needs revisiting"
    )
    assert not (cols & {"question_id", "opened_question_id"}), (
        "activity_steps now references a question; same conclusion applies"
    )
    # Sanity: it is a project-step table, so the project link must exist. If
    # this ever fails the fixture is reading the wrong table and the two
    # assertions above would be vacuously true.
    assert "project_id" in cols


@pytest.mark.asyncio
async def test_a_goal_is_unreachable_from_an_attempt_by_joining(engine) -> None:
    """Proven against the live database, not by reading a constant.

    The attempt-to-goal join does not merely return no rows -- SQLite refuses
    to resolve it at all, because the column the join needs does not exist.
    That refusal IS the proof, so it is asserted rather than left to surface
    as an unexpected error.
    """
    async with engine.connect() as conn:
        with pytest.raises(OperationalError, match="goal_id"):
            await conn.execute(
                text(
                    "SELECT COUNT(*) FROM activity_attempts a "
                    "JOIN activity_steps s ON s.step_id = a.step_id "
                    "JOIN goals g ON g.goal_id = s.goal_id"
                )
            )


@pytest.mark.asyncio
async def test_the_only_column_the_step_world_shares_is_a_timestamp(engine) -> None:
    """Named explicitly, so the next reader does not re-derive it.

    ``created_at`` is the only column common to the step, goal and question
    tables. It is a time, not a relation -- which is precisely why the bridge
    does not exist.
    """
    steps = await _columns(engine, "activity_steps")
    goal_steps = await _columns(engine, "goal_steps")
    questions = await _columns(engine, "project_questions")
    assert (steps & goal_steps & questions) == {"created_at"}


# --- the unbuilt bridge ------------------------------------------------------


@pytest.mark.asyncio
async def test_life_activities_has_a_goal_id_and_is_never_read_or_written(
    engine,
) -> None:
    """The intended bridge exists on paper and is dead in code.

    ``life_activities`` is the one table carrying ``goal_id`` next to life
    state. Nothing reads or writes it. If you are wiring it up on purpose,
    update this test to assert what you built -- do not delete it silently.
    """
    cols = await _columns(engine, "life_activities")
    assert "goal_id" in cols, "the bridge column is what makes this table the bridge"

    # Executable references only. A mention inside a docstring or comment is
    # prose about the gap, not a consumer -- and activity_outcome.py names the
    # table in its module docstring precisely so the next reader knows where a
    # bridge would go.
    hits = [
        path.relative_to(_SRC).as_posix()
        for path in sorted(_SRC.rglob("*.py"))
        if _names_table_in_code(path)
    ]
    # Only the migration that creates it. Any other module naming it in
    # executable code means a consumer appeared, and this record of the gap is
    # now out of date.
    assert hits == ["store/db.py"], (
        f"life_activities is now referenced by {hits}; the bridge may be "
        "built -- update this test and UNLINKED_KINDS to match reality"
    )


_SRC = Path(__file__).resolve().parents[1] / "core" / "src" / "sora"
_TABLE = "life_activities"


def _names_table_in_code(path: Path) -> bool:
    """True when the table name appears in executable code, not in prose.

    Collects every string literal in the module, then removes the ones that
    ARE docstrings (a bare string in statement position). A substring search
    over raw text would flag this repository's own explanation of the gap,
    which is exactly the false positive worth avoiding.
    """
    import ast

    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return False
    docstring_ids = {
        id(node)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
    }
    return any(
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and _TABLE in node.value
        and id(node) not in docstring_ids
        # A plain f-string used as an SQL literal is executable, a bare
        # string in statement position is prose; Expression statements were
        # already excluded above.
        for node in ast.walk(tree)
    )


# --- the read face reports the distinction ----------------------------------


@pytest.mark.asyncio
async def test_the_read_face_reports_both_gaps_separately(engine) -> None:
    """A caller must be able to tell "needs a consumer" from "needs a bridge"."""
    from datetime import UTC, datetime

    from sora.application.activity import ActivityStore
    from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
    from sora.application.activity_execution import (
        ActivityStepService,
        LocalCurationExecutor,
        StepCommand,
    )
    from sora.cognition.store import CognitionStore
    from sora.ports.clock import FakeClock

    now = datetime(2026, 10, 13, 4, 0, tzinfo=UTC)
    clock = FakeClock(now)
    activity = ActivityStore(engine)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id="decidability",
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(request_count=10, input_tokens=9_000, output_tokens=2_000),
    )
    service.register_executor(LocalCurationExecutor())
    project = await activity.create_story(title="片段集", owner="shared")
    src = await CognitionStore(engine).append_evidence(content="来源", source="test")
    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="memory_curation",
            actor="user",
            trigger="manual",
            idempotency_key="dec-1",
            expected_project_revision=int(project["revision"]),
            input_refs=({"source_id": src, "revision": 1},),
        )
    )
    view = await service.classify(str(snapshot.attempt_id))
    assert view["pending_consumer"] == ["knowledge_candidate"]
    assert view["unlinked"] == ["goal_completed", "goal_progress", "question_opened"]
    assert view["outcome"] not in view["unlinked"]
    assert view["outcome"] not in view["pending_consumer"]