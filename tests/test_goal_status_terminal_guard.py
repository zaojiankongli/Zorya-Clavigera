"""§4: a terminal goal stays terminal on every write path, not just advance.

goals-life §4: 失败和放弃有原因，不能为了叙事假装完成.

``test_advance_terminal_guard.py`` guarded ``advance_goal`` after a probe
showed it rewriting ``failed`` into ``done``. The probe that motivated THIS
file walks the other write path -- ``set_goal_status``, the one the shell's
``goal.status`` command goes through:

- ``completed -> active`` revived a finished goal (§4's diagram has no edge
  out of a terminal state);
- ``failed -> completed`` erased the reason in the same UPDATE that claimed
  success, so the row afterwards recorded only "finished";
- a refusal discipline that only ``advance_goal`` enforces buys nothing: the
  test for the previous slice even says so ("if some other path could
  resurrect a failed goal...") and then only checked the READ face.

Three layers are pinned here, matching how the advance slice justified its
own: the behaviour (refused), the residue (reason byte-identical after the
refusal), and the SQL shape (the UPDATE still carries NOT IN) -- a behavioural
test alone cannot say which clause was removed next time.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio

from sora.application.life import (
    GOAL_DONE_STATUS,
    TERMINAL_GOAL_STATUSES,
    GoalLifeStore,
)
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 14, 4, 0, tzinfo=UTC)

# Every state §4 (plus the legacy ``done``) declares final. Parametrised as
# (status, reason) so each case can build its own goal: you cannot reach a
# second terminal state from the first -- that is the whole point of this file.
TERMINALS = [
    ("completed", None),
    ("failed", "材料与设想对不上"),
    ("abandoned", "这条线她自己不想走了"),
    (GOAL_DONE_STATUS, None),
]

# Where a caller would try to push a terminal goal. ``active`` is the revival
# case; the same terminal status is the "silently rewrite history" case.
TARGETS = ["active", "paused", "completed", "failed"]


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "goal-status-guard.db")
    applied = await apply_migrations(engine)
    assert "0044_goal_reason" in applied
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


def _store(engine, clock) -> GoalLifeStore:  # type: ignore[no-untyped-def]
    return GoalLifeStore(engine, clock=clock)


async def _terminal_goal(store: GoalLifeStore, status: str, reason: str | None):
    goal = await store.create_goal(title="先走到终态", steps=["一步"])
    return await store.set_goal_status(goal["goal_id"], status, reason=reason)


# --- the core regression ----------------------------------------------------


def test_the_terminal_set_is_section_4s_final_states() -> None:
    """The constant is the spec, so it is pinned against the spec.

    §4: ``-> blocked / paused / completed / failed / abandoned`` -- the last
    three are where the diagram stops. ``done`` joins because advance_goal
    writes it; ``blocked``/``paused`` must NOT be here (§17 criterion 3).
    """
    assert TERMINAL_GOAL_STATUSES == frozenset(
        {"completed", "failed", "abandoned", GOAL_DONE_STATUS}
    )
    assert "paused" not in TERMINAL_GOAL_STATUSES
    assert "blocked" not in TERMINAL_GOAL_STATUSES


@pytest.mark.asyncio
@pytest.mark.parametrize("status,reason", TERMINALS)
@pytest.mark.parametrize("target", TARGETS)
async def test_a_terminal_goal_is_refused_on_every_write(
    engine, clock, status, reason, target
) -> None:
    """§4's exits are exits for set_goal_status too.

    Refusal is the only honest answer: accepting the write would either
    revive a finished goal or erase the record of a failure while claiming
    success -- the exact sentence §4 forbids, on the path the shell uses.
    """
    store = _store(engine, clock)
    goal = await _terminal_goal(store, status, reason)
    assert goal is not None

    with pytest.raises(ValueError):
        await store.set_goal_status(goal["goal_id"], target, reason="另说一个原因")

    after = await store.get_goal(goal["goal_id"])
    assert after is not None
    assert after["status"] == status, f"a {status} goal became {after['status']!r}"
    assert after["reason"] == reason, (
        "the refused write must not touch the reason: erasing it is how "
        "failed->completed used to succeed"
    )


@pytest.mark.asyncio
async def test_a_refused_rewrite_does_not_erase_the_failure_reason(
    engine, clock
) -> None:
    """The probe's exact walk, end to end.

    Before this slice: set failed (reason kept), then set completed -- the
    single UPDATE wrote status='completed' AND reason=NULL, so afterwards the
    goal read as an unqualified success.
    """
    store = _store(engine, clock)
    goal = await store.create_goal(title="矛盾行", steps=["唯一一步"])
    await store.set_goal_status(goal["goal_id"], "failed", reason="做不成")

    with pytest.raises(ValueError):
        await store.set_goal_status(goal["goal_id"], "completed")

    after = await store.get_goal(goal["goal_id"])
    assert after is not None
    assert after["status"] == "failed"
    assert after["reason"] == "做不成"


@pytest.mark.asyncio
async def test_the_refusal_names_the_state_it_found(engine, clock) -> None:
    """The IPC handler forwards ValueError's message verbatim to the shell.

    A refusal that says only "error" leaves the shell unable to distinguish
    "this goal is finished" from "no reason was given" -- both arrive as
    goal_error, so the message is the entire diagnosis.
    """
    store = _store(engine, clock)
    goal = await _terminal_goal(store, "completed", None)
    assert goal is not None

    with pytest.raises(ValueError) as excinfo:
        await store.set_goal_status(goal["goal_id"], "active")

    assert "completed" in str(excinfo.value)


# --- the guard does not over-freeze -----------------------------------------


@pytest.mark.asyncio
async def test_pause_and_resume_between_non_terminal_states_still_work(
    engine, clock
) -> None:
    """§17 criterion 3: pause her own project, then resume the same step.

    Freezing terminal states must not freeze ``paused``/``blocked`` -- §4
    lists them as exits FROM active, and a pause she could never leave would
    turn §17's requirement into its opposite.
    """
    store = _store(engine, clock)
    goal = await store.create_goal(title="暂停再恢复", steps=["一步"])

    paused = await store.set_goal_status(goal["goal_id"], "paused")
    assert paused is not None and paused["status"] == "paused"

    resumed = await store.set_goal_status(goal["goal_id"], "active")
    assert resumed is not None and resumed["status"] == "active"

    blocked = await store.set_goal_status(goal["goal_id"], "blocked")
    assert blocked is not None and blocked["status"] == "blocked"

    cleared = await store.set_goal_status(goal["goal_id"], "active")
    assert cleared is not None and cleared["status"] == "active"


@pytest.mark.asyncio
async def test_a_missing_goal_still_answers_none_rather_than_raising(
    engine, clock
) -> None:
    """Absence is an answer, not an error (same contract as advance_goal)."""
    assert await _store(engine, clock).set_goal_status("no-such-goal", "active") is None


# --- the same rule over IPC --------------------------------------------------


@pytest.mark.asyncio
async def test_the_shell_cannot_revive_a_terminal_goal(engine, clock) -> None:
    """Reachable through the shell, not only by calling the store.

    ``goal.status`` is the transport the previous slices relied on for the
    reason discipline; the terminal guard has to hold there too, or a shell
    (or a scripted client) can do what the store refuses.
    """
    from starlette.testclient import TestClient

    from sora.ipc import CoreContext, create_ipc_app

    token = "goal-terminal-token"

    async def health() -> bool:
        return True

    store = _store(engine, clock)
    goal = await _terminal_goal(store, "failed", reason="做不成")
    assert goal is not None
    ctx = CoreContext(
        token=token,
        data_dir=str(Path(engine.url.database or ".")),
        health_fn=health,
        goals=store,
    )
    client = TestClient(create_ipc_app(ctx))
    with client:

        def call(type_: str, payload: dict) -> dict:
            with client.websocket_connect("/ws") as ws:
                ws.send_json(
                    {
                        "v": 1,
                        "id": str(uuid4()),
                        "revision": 0,
                        "type": "auth",
                        "payload": {"token": token},
                    }
                )
                assert ws.receive_json()["type"] == "hello.ack"
                ws.send_json(
                    {
                        "v": 1,
                        "id": str(uuid4()),
                        "revision": 0,
                        "type": type_,
                        "payload": payload,
                    }
                )
                return ws.receive_json()

        refused = call(
            "goal.status", {"goal_id": goal["goal_id"], "status": "active"}
        )
        assert refused["type"] == "error"
        assert refused["payload"]["code"] == "goal_error"
        assert "failed" in refused["payload"]["message"], (
            "the shell must be told WHY it was refused, and the state it "
            "tried to leave is the whole reason"
        )

        # And the row did not move underneath the refusal.
        current = await store.get_goal(goal["goal_id"])
        assert current is not None
        assert current["status"] == "failed"
        assert current["reason"] == "做不成"


# --- the structural pin ------------------------------------------------------


def test_set_goal_status_update_carries_the_terminal_guard() -> None:
    """Pin the SQL shape, not just the behaviour.

    The entry-point check and the WHERE clause are two layers over one rule.
    Behaviour tests only exercise the first; if someone deletes the clause
    (or writes a future fourth UPDATE goals that copies the unguarded shape),
    this is what turns red. Mirrors test_both_done_updates_carry_the_status_
    guard on the advance path.

    The clause is built from ``TERMINAL_GOAL_STATUSES`` at call time, so the
    pin asserts the guard is present in the WHERE *and* still DERIVED from the
    constant. A hand-written ``'completed','failed',..`` list would satisfy
    presence while guaranteeing drift the day §4 gains a terminal state --
    the interpolation is the proof it comes from one place.

    A negative control taught the exact form: asserting ``"NOT IN"`` and
    ``"terminal_sql"`` as two loose substrings was fooled by deleting the
    clause and leaving a comment mentioning "NOT IN" next to the untouched
    ``terminal_sql = ...`` assignment. Requiring the *combined* fragment
    ``status NOT IN ({terminal_sql})`` means neither part can satisfy the
    pin alone.
    """
    import inspect

    source = inspect.getsource(GoalLifeStore.set_goal_status)
    assert "status NOT IN ({terminal_sql})" in source, (
        "set_goal_status's UPDATE lost the terminal guard (or stopped "
        "deriving it from TERMINAL_GOAL_STATUSES); the entry check alone is "
        "one deleted line away from the original defect"
    )
