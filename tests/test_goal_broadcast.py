"""A goal change must reach EVERY window, not only the one that asked (11.5).

WHY THIS EXISTS
---------------
A command reply reaches only its requester. A goal, though, belongs to the
relationship: a proposal made in one window -- or by her own step -- has to appear
in the other one, or the user has to reload to see it. The shell reacts to the push
by re-reading the lists, so the payload only has to name the goal.

This is the Core half of the shell surface added in
docs/compose/spec/goal-surface-20261019.md: the browser journey proves the shell
shows a proposal that another client made, and this test pins the push itself.
"""

from __future__ import annotations

import pytest

from sora.ipc.handlers.autonomy import goal_accept, goal_advance, goal_propose, goal_status
from sora.protocol.messages import Envelope


class _Goals:
    """The store stub: what matters is WHICH goal comes back, not the SQL."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def propose_goal(self, **kwargs) -> dict:
        self.calls.append("propose")
        return {"goal_id": "g1", "title": "T", "status": "candidate"}

    async def accept_goal(self, goal_id: str) -> dict:
        self.calls.append("accept")
        return {"goal_id": goal_id, "title": "T", "status": "accepted"}

    async def advance_goal(self, goal_id: str) -> dict:
        self.calls.append("advance")
        return {"goal_id": goal_id, "title": "T", "status": "active"}

    async def set_goal_status(self, goal_id: str, status: str, reason=None) -> dict:
        self.calls.append("status")
        return {"goal_id": goal_id, "title": "T", "status": status}


class _Ctx:
    def __init__(self) -> None:
        self.goals = _Goals()
        self.emitted: list[tuple[str, dict]] = []

    async def emit(self, type_: str, payload: dict) -> None:
        self.emitted.append((type_, payload))


@pytest.mark.asyncio
async def test_a_proposal_is_pushed_to_every_window() -> None:
    ctx = _Ctx()
    reply = await goal_propose(
        ctx,
        Envelope(
            type="goal.propose",
            payload={"title": "T", "success_criteria": "C"},
        ),
    )
    assert reply.type == "goal.state"
    assert ctx.emitted, "the change was not pushed to the other windows"
    pushed_type, pushed_payload = ctx.emitted[-1]
    assert pushed_type == "goal.state"
    assert pushed_payload["goal"]["goal_id"] == "g1"


@pytest.mark.asyncio
async def test_accepting_advance_and_status_are_pushed_too() -> None:
    ctx = _Ctx()
    await goal_accept(ctx, Envelope(type="goal.accept", payload={"goal_id": "g1"}))
    await goal_advance(ctx, Envelope(type="goal.advance", payload={"goal_id": "g1"}))
    await goal_status(
        ctx, Envelope(type="goal.status", payload={"goal_id": "g1", "status": "done"})
    )
    assert [t for t, _ in ctx.emitted] == ["goal.state"] * 3, (
        "every mutating command changes what the user sees, so every one pushes"
    )


@pytest.mark.asyncio
async def test_a_refused_proposal_pushes_nothing() -> None:
    """A refusal is not a change: pushing it would tell other windows about a
    goal that does not exist."""

    class _Refusing(_Goals):
        async def propose_goal(self, **kwargs) -> dict:
            raise ValueError("a candidate needs an understandable success criterion")

    ctx = _Ctx()
    ctx.goals = _Refusing()
    reply = await goal_propose(ctx, Envelope(type="goal.propose", payload={"title": "T"}))
    assert reply.type == "error"
    assert not ctx.emitted
