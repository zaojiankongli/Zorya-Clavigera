"""The shell must have a window onto Core's goal lifecycle (11.5).

WHY THIS EXISTS
---------------
Core has had goal.propose / goal.accept / goal.explain over IPC since the goals
slice landed, and the shell used NONE of it. So:

* her proposals were invisible, and a proposal nobody can see is a proposal that
  can never be accepted (the store refuses a criterion-free one, so the criterion
  is part of the message);
* there was no way to ask what she is busy with and why.

The plan already flagged this as 「壳侧无提案 UI / 壳侧无解释 UI」. These checks pin
the wiring on both sides, statically, because the runtime proof is the browser
journey (shell/e2e/goal.e2e.mjs):

  1. the shell READS the lists (goal.list) and ACTS on them (goal.accept),
  2. the card renders a proposal with its success criterion, and
  3. Core PUSHES a goal change to every window, so a proposal made elsewhere
     appears without a reload.

Point 3 is a Core behaviour that had to be ADDED: a command reply reaches only
its requester, so a proposal made in one window (or by her own step) was invisible
in the other one until a reload.
"""

from __future__ import annotations

import pathlib

REPO = pathlib.Path(__file__).resolve().parents[1]
COMPANION = REPO / "shell" / "src" / "composables" / "useCompanion.ts"
CARD = REPO / "shell" / "src" / "components" / "GoalCard.vue"
APP = REPO / "shell" / "src" / "App.vue"
AUTONOMY = REPO / "core" / "src" / "sora" / "ipc" / "handlers" / "autonomy.py"
JOURNEY = REPO / "shell" / "e2e" / "goal.e2e.mjs"


def test_the_shell_reads_and_acts_on_goals() -> None:
    source = COMPANION.read_text(encoding="utf-8")
    assert 'send("goal.list"' in source, "the shell must read the goal lists"
    assert 'send("goal.accept"' in source, "and be able to accept a proposal"
    assert 'send("goal.explain"' in source, "and be able to ask why"


def test_the_three_states_are_read_as_two_lists() -> None:
    """candidate (a proposal) is NOT the same thing as accepted/active.

    A goal the user just accepted must not vanish from the screen at the exact
    moment they said yes -- but it is also not a proposal any more. So the shell
    reads three statuses and shows two lists.
    """
    source = COMPANION.read_text(encoding="utf-8")
    for status in ("active", "accepted", "candidate"):
        assert f'{{ status: "{status}" }}' in source, f"the {status} list is not read"


def test_the_card_shows_the_criterion_and_the_actions() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="goal-proposals"' in card, "proposals need their own list"
    assert "算完成的条件" in card, "the criterion is what makes a proposal acceptable"
    assert 'data-testid="goal-accept"' in card
    assert 'data-testid="goal-explain-row"' in card, "each goal must explain itself"


def test_the_card_is_wired_into_the_conversation() -> None:
    app = APP.read_text(encoding="utf-8")
    assert "GoalCard" in app, "the card is not mounted at all"
    assert ":goals=" in app and ":proposals=" in app, "the lists are not passed in"
    assert "goalProposals" in app, "the proposal list is not passed in"


def test_core_pushes_goal_changes_to_every_window() -> None:
    """A command reply reaches only its requester; a goal belongs to everyone."""
    source = AUTONOMY.read_text(encoding="utf-8")
    assert "_broadcast_goal" in source, "the push helper is missing"
    assert 'await ctx.emit("goal.state"' in source, "the push itself is missing"
    # Every mutating command must push: propose, accept, advance, status.
    assert source.count("await _broadcast_goal(ctx, goal)") >= 4, (
        "propose / accept / advance / status all change what the user sees"
    )


def test_the_journey_covers_the_whole_loop() -> None:
    journey = JOURNEY.read_text(encoding="utf-8")
    assert "goal.propose" in journey, "the journey must make a real proposal"
    assert "goal-accept" in journey, "and accept it"
    assert "goal-explain-row" in journey, "and ask why"
