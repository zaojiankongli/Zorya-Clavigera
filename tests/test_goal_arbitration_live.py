"""§5: goal selection has a caller at last.

goals-life §5 asks which goal she should work on -- ten weighted factors under
four hard constraints. None of that is implemented, and the function written to
answer it (``decide_initiative``) had **zero callers**: goals could be created,
advanced, failed and completed, and no production path ever chose anything
because of one. ``grep decide_initiative core/src/sora`` returned exactly one
hit, the ``def`` itself.

This file pins the thin wire that now exists, and -- just as importantly --
what it deliberately does NOT do:

- the producer proposes ``wait``, never ``act``, because the autonomy executor
  accepts only ``NEXT_STEP_STALLED_KIND``. An ``act`` candidate here would be
  refused at the gate: wired-looking, doing nothing, which is the shape C3
  left behind;
- it stays silent when another producer already spoke this tick;
- it stays silent when she has no active goal;
- it reaches no Provider.

The assembly pin matters more than the behaviour: a producer nobody registered
behaves exactly like the dead function it replaces, and only the pin can tell
those two apart.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.life import GoalLifeStore, InitiativeStore
from sora.application.life_loop import (
    DEFAULT_NEXT_STEP_IDLE,
    GOAL_WAIT_KIND,
    NEXT_STEP_STALLED_KIND,
    run_goal_wait_producer,
)
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 13, 4, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "arbitration.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


async def _goal(engine, clock, *, title: str, steps: list[str] | None):  # type: ignore[no-untyped-def]
    return await GoalLifeStore(engine, clock=clock).create_goal(title=title, steps=steps)


async def _report(engine, clock):  # type: ignore[no-untyped-def]
    return await run_goal_wait_producer(
        now=clock.now(),
        goals=GoalLifeStore(engine, clock=clock),
        initiatives=InitiativeStore(engine, clock=clock),
    )


async def _stored(engine, clock) -> dict:  # type: ignore[no-untyped-def]
    """The stored row, which is where the payload actually lives.

    ``propose()`` returns a summary without the payload; the executor reads it
    from ``list_proposed``. Tests must look where the product looks.
    """
    rows = await InitiativeStore(engine, clock=clock).list_proposed(limit=10)
    return rows[0]


# --- the wire exists --------------------------------------------------------


def test_the_goal_producer_is_registered_in_the_heartbeat() -> None:
    """The pin that a behavioural test cannot provide.

    An unregistered producer behaves exactly like the dead function it
    replaces: nothing happens, every tick, and nothing fails.
    """
    import inspect

    from sora import app as app_module

    source = inspect.getsource(app_module)
    assert "goal_wait" in source, "the producer id must be registered"
    assert "run_goal_wait_producer" in source, "the handler must be wired"
    # Registered LAST, because it yields to everyone else this tick.
    assert source.index('producer_id="agenda_due"') < source.index(
        'producer_id="goal_wait"'
    ), (
        "goal_wait must run after the producers it defers to, otherwise the "
        "tick state it reads is always zero"
    )


def test_decide_initiative_is_not_the_wire_we_relied_on() -> None:
    """Record what was true before, so the change is legible later.

    ``decide_initiative`` stays in the tree (deleting a public function is a
    different decision) but this asserts the property that motivated this
    slice, so a future reader sees it was measured rather than assumed.
    """
    import inspect

    from sora.application.life import decide_initiative

    params = list(inspect.signature(decide_initiative).parameters)
    assert params == ["goals", "initiatives", "metacog_action", "user_just_spoke"], (
        "its entire context is these four; §5's ten factors and four hard "
        "constraints are not among them"
    )


# --- behaviour --------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_active_goal_with_pending_steps_yields_a_wait(engine, clock) -> None:
    await _goal(engine, clock, title="她答应过要完成的事", steps=["交付"])
    report = await _report(engine, clock)
    assert report.proposed == 1
    assert report.kinds == (GOAL_WAIT_KIND,)
    assert report.candidates[0]["kind"] == GOAL_WAIT_KIND
    stored = await _stored(engine, clock)
    assert stored["kind"] == GOAL_WAIT_KIND
    assert stored["payload"]["next_step"] == "交付"


@pytest.mark.asyncio
async def test_no_active_goal_proposes_nothing(engine, clock) -> None:
    """Quiet discipline: no goal is not a reason to speak."""
    report = await _report(engine, clock)
    assert report.proposed == 0
    assert report.candidates == ()


@pytest.mark.asyncio
async def test_a_goal_out_of_active_proposes_nothing(engine, clock) -> None:
    store = GoalLifeStore(engine, clock=clock)
    goal = await store.create_goal(title="停下的目标", steps=["做事"])
    await store.set_goal_status(goal["goal_id"], "paused")

    report = await _report(engine, clock)

    assert report.proposed == 0, (
        "a paused goal is a held goal (§5: 可以暂停，但保留恢复点); "
        "proposing work on it would be the resume nobody asked for"
    )


@pytest.mark.asyncio
async def test_a_failed_goal_proposes_nothing(engine, clock) -> None:
    """Carries the terminal-guard discipline into this path."""
    store = GoalLifeStore(engine, clock=clock)
    goal = await store.create_goal(title="失败的目标", steps=["做事"])
    await store.set_goal_status(goal["goal_id"], "failed", reason="做不成")

    assert (await _report(engine, clock)).proposed == 0


@pytest.mark.asyncio
async def test_no_act_is_ever_proposed(engine, clock) -> None:
    """§5's selection must not become an autonomous trigger.

    The executor refuses anything that is not NEXT_STEP_STALLED_KIND as
    ``not_executable``; an ``act`` candidate here would be refused at the gate,
    which looks wired and does nothing.
    """
    await _goal(engine, clock, title="目标", steps=["第一步", "第二步"])
    report = await _report(engine, clock)
    assert all(c["kind"] != "act" for c in report.candidates)
    assert GOAL_WAIT_KIND != NEXT_STEP_STALLED_KIND


@pytest.mark.asyncio
async def test_a_wait_candidate_is_not_executable(engine, clock) -> None:
    """It is visible and feedback-able, but the executor still refuses it."""
    await _goal(engine, clock, title="目标", steps=["做事"])
    await _report(engine, clock)
    stored = await _stored(engine, clock)
    # Same predicate the executor applies in activity_autonomy.py.
    assert stored["kind"] != NEXT_STEP_STALLED_KIND, (
        "if this ever becomes executable, the autonomy gate is being bypassed "
        "and this file needs a second look"
    )


@pytest.mark.asyncio
async def test_an_active_goal_with_no_steps_still_waits_without_claiming_work(
    engine, clock
) -> None:
    """§5: 可以暂停，但保留恢复点 -- and never pretend there is a next step."""
    await _goal(engine, clock, title="没有步骤的目标", steps=None)
    report = await _report(engine, clock)
    assert report.proposed == 1
    stored = await _stored(engine, clock)
    assert stored["payload"]["next_step"] is None, (
        "no pending step means no next step to name; inventing one is the "
        "fabrication this whole slice family exists to prevent"
    )


@pytest.mark.asyncio
async def test_repeated_ticks_do_not_stack_identical_candidates(
    engine, clock
) -> None:
    """`propose` always inserts; the producer must dedupe.

    Caught by this test, not by reading: the first version proposed every
    tick, and a heartbeat running every few minutes would then accumulate one
    identical candidate per tick forever -- the same "looks wired, does
    nothing" failure in a new costume (here: a queue of identical noise).
    """
    await _goal(engine, clock, title="目标", steps=["做事"])

    first = await _report(engine, clock)
    assert first.proposed == 1
    first_id = first.candidates[0]["candidate_id"]

    for _ in range(3):
        later = await _report(engine, clock)
        assert later.proposed == 0, (
            "an unchanged goal must not produce a second live candidate"
        )
        assert later.candidates == ()

    stored = await _stored(engine, clock)
    assert stored["candidate_id"] == first_id, (
        "the one live candidate is still the original"
    )


@pytest.mark.asyncio
async def test_the_producer_reaches_no_model_port(engine, clock) -> None:
    """Zero-Provider discipline, checked on calls rather than on words.

    A substring search over the source would match this repository's own
    sentence saying the producer touches no Provider, which is exactly the
    false positive that makes such a test worthless. What matters is which
    attributes the function reads: a model port would show up as ``.generate``,
    ``.stream``, ``.complete`` or a ``model`` attribute.
    """
    import ast
    import inspect

    from sora.application import life_loop

    tree = ast.parse(inspect.getsource(life_loop.run_goal_wait_producer))
    called: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            called.add(node.attr)
    for forbidden in ("generate", "stream", "complete", "invoke", "acreate"):
        assert forbidden not in called, (
            f"the goal producer calls {forbidden!r}; this path must be pure "
            "local reads plus propose()"
        )
    # And it really did run on a real engine, producing no network work.
    await _goal(engine, clock, title="目标", steps=["做事"])
    report = await _report(engine, clock)
    assert report.proposed == 1
    _ = (DEFAULT_NEXT_STEP_IDLE, timedelta, engine)