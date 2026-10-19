"""The shell must have a window onto Core's goal lifecycle (11.5).

WHY THIS EXISTS
---------------
Core has had goal.propose / goal.accept / goal.explain / goal.list over IPC since the
goals slice landed, and the shell used NONE of it. So:

* her proposals were invisible, and a proposal nobody can see is a proposal that
  can never be accepted (the store refuses a criterion-free one, so the criterion
  is part of the message);
* there was no way to ask what she is busy with and why;
* and the user could not state a goal of their own at all.

The plan already flagged this as 「壳侧无提案 UI / 壳侧无解释 UI」. These checks pin
the wiring on both sides, statically, because the runtime proof is the browser
journey (shell/e2e/goal.e2e.mjs):

  1. the shell READS the lists (goal.list) and ACTS on them (goal.accept),
  2. the card renders a proposal with its success criterion,
  3. the user can set a goal of their own (goal.create, owner="user"),
  4. Core PUSHES a goal change to every window, so a proposal made elsewhere
     appears without a reload.

Point 3 came from a real gap the first version left open: the card could adopt but
not create, so a person could answer her proposals and never state one. The card
therefore renders even when there is nothing to show -- otherwise the entry point
would be unreachable exactly when it is most needed.

Point 4 is a Core behaviour that had to be ADDED: a command reply reaches only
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
LIFE = REPO / "core" / "src" / "sora" / "application" / "life.py"


def test_the_shell_reads_and_acts_on_goals() -> None:
    source = COMPANION.read_text(encoding="utf-8")
    assert 'send("goal.list"' in source, "the shell must read the goal lists"
    assert 'send("goal.accept"' in source, "and be able to accept a proposal"
    assert 'send("goal.explain"' in source, "and be able to ask why"
    assert "goal.create" in source, "and be able to set one"


def test_the_three_states_are_read_as_two_lists() -> None:
    """candidate (a proposal) is NOT the same thing as accepted/active.

    A goal the user just accepted must not vanish from the screen at the exact
    moment they said yes -- but it is also not a proposal any more. So the shell
    reads three statuses and shows two lists.
    """
    source = COMPANION.read_text(encoding="utf-8")
    for status in ("active", "accepted", "paused", "candidate"):
        assert f'status: "{status}"' in source, f"the {status} list is not read"


def test_a_stale_read_cannot_overwrite_a_newer_one() -> None:
    """A slow earlier read must not undo a newer one.

    Measured 2026-07-20: accepting a proposal fires TWO refreshes (the command
    reply and the broadcast), and without a guard the slower one -- which had read
    the pre-accept state -- could win, so the accepted goal was missing from the
    list the user was looking at.
    """
    source = COMPANION.read_text(encoding="utf-8")
    assert "goalsRefreshToken" in source, "the refreshes are not versioned"
    assert "if (token !== goalsRefreshToken) return;" in source, (
        "a stale read must be dropped, not applied"
    )


def test_the_card_shows_the_criterion_and_the_actions() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="goal-proposals"' in card, "proposals need their own list"
    assert "算完成的条件" in card, "the criterion is what makes a proposal acceptable"
    assert 'data-testid="goal-accept"' in card
    assert 'data-testid="goal-explain-row"' in card, "each goal must explain itself"


def test_the_card_uses_core_s_own_kind_vocabulary() -> None:
    """The first version of the card invented words Core never writes.

    Core's ladder is value / development / project / activity (life.py
    GOAL_TYPE_LADDER). The card shipped task/habit, which do not exist, so a
    growth-direction goal would have been labelled with a word the store cannot
    produce. The vocabulary is read from Core, not remembered by the shell.
    """
    card = CARD.read_text(encoding="utf-8")
    life = LIFE.read_text(encoding="utf-8")
    ladder = 'GOAL_TYPE_LADDER: tuple[str, ...] = ("value", "development", "project", "activity")'
    assert ladder in life, (
        "Core's ladder changed; the card's labels must be checked again"
    )
    for kind in ("value", "development", "project", "activity"):
        assert f'{kind}: ' in card, f"the card does not label the {kind} kind"
    for invented in ("task:", "habit:", "curiosity:"):
        assert invented not in card, f"{invented} is not a kind Core writes"


def test_the_user_can_set_a_goal_and_the_entry_is_reachable() -> None:
    """A goal the user states goes straight to active, owned by the user.

    Core's goal.create is the fast path and asks for no success criterion -- that
    requirement belongs to the candidate edge, where HER proposals live. The owner
    is "user" because §3 keeps the three vocabularies apart on purpose.
    """
    source = COMPANION.read_text(encoding="utf-8")
    assert '"goal.create"' in source
    assert 'owner: "user"' in source, "the user's goal must be owned by the user"
    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="goal-create-open"' in card
    assert 'data-testid="goal-create-title"' in card
    assert 'data-testid="goal-create-submit"' in card
    app = APP.read_text(encoding="utf-8")
    assert 'v-if="authed"' in app, (
        "the card must render even with no goals, or the entry point is unreachable"
    )


def test_a_goal_can_be_finished_or_put_aside() -> None:
    """A goal that can never be finished is a wish.

    Core's own rule is that a goal may not be "pretended complete" for the sake of
    the narrative -- but the USER saying "this one is done" is a fact the store
    cannot check and only they can. set_goal_status asks for a reason only when a
    goal FAILS or is ABANDONED, so these two transitions need none.
    """
    source = COMPANION.read_text(encoding="utf-8")
    assert '"goal.status"' in source, "the shell must be able to move a goal"
    assert '"completed"' in source and '"paused"' in source
    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="goal-complete"' in card, "there must be a way to finish a goal"
    assert 'data-testid="goal-pause"' in card, "and a way to put one aside"
    assert "已放一放" in card, (
        "a paused goal must SHOW its state -- the button label is 先放一放, the "
        "state marker says 已放一放, and the two must not read the same"
    )
    app = APP.read_text(encoding="utf-8")
    assert "GoalCard" in app, "the card is not mounted at all"
    assert ":goals=" in app and ":proposals=" in app, "the lists are not passed in"
    assert "goalProposals" in app, "the proposal list is not passed in"


def test_the_three_owners_are_three_lists_not_one_todo_list() -> None:
    """§3 keeps the three owners apart.

    The store can answer for ONE owner at a time (list_goals(owner=...)); the card
    is where that separation becomes visible. A single list with a 「你的」/「她的」
    marker in front of each row is the merged list §3 refuses -- a marker labels
    it, it does not separate it.
    """
    source = COMPANION.read_text(encoding="utf-8")
    assert "goalOwnerFilter" in source, "the shell must be able to ask for one owner"
    assert "setGoalOwnerFilter" in source
    assert "{ ...owner, status:" in source, (
        "every list read must carry the owner filter -- a filter that only some "
        "reads honour would leak the other owners' goals back in"
    )
    card = CARD.read_text(encoding="utf-8")
    # The testids are built from the segment values, so the VALUES are what must be
    # pinned -- the template expression is checked too, so a rename is visible.
    assert "'goal-owner-' + segment.value" in card, (
        "the segment buttons must carry a stable testid built from their value"
    )
    for value in ("all", "user", "companion", "shared"):
        assert f'value: "{value}"' in card, f"the {value} segment is missing"
    assert "ownerFilter" in card, "the card must know which segment is active"


def test_finished_goals_leave_the_list_but_do_not_vanish() -> None:
    """A click on 做完了 that empties the screen reads as "the app swallowed it".

    A finished goal is not work in progress, so it leaves the working list -- but
    the record stays visible (「最近做完」). The same class of defect as the loading
    bubble: an event that happens without a trace of itself.
    """
    source = COMPANION.read_text(encoding="utf-8")
    assert "goalsCompleted" in source, "finished goals must be read"
    assert 'status: "completed"' in source, "and the list must ask for that status"
    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="goal-completed"' in card, (
        "the finished goals need a place on screen -- otherwise finishing one looks "
        "like losing it"
    )
    assert "最近做完" in card


def test_the_card_lives_inside_the_scrollable_log() -> None:
    """A card above the pane steals the column's fixed height.

    Measured 2026-07-20: as a sibling of the chat pane, the goal card pushed the
    composer out of reach -- the send button ended up under the footer on the
    desktop journey and below the fold on the mobile one. Two browser journeys
    went red on it. Inside the log it scrolls with the conversation and cannot
    take the send button away.
    """
    pane = (REPO / "shell" / "src" / "components" / "ChatPane.vue").read_text(
        encoding="utf-8"
    )
    app = APP.read_text(encoding="utf-8")
    assert '<slot name="top" />' in pane, "the pane has no place for the card"
    log = pane.split('<div class="chat-log"', 1)[1].split("<article v-for", 1)[0]
    assert '<slot name="top" />' in log, (
        "the slot must be INSIDE the scrollable log, not next to it"
    )
    assert "<template #top>" in app, "the card is not passed into that slot"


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
    assert "goal-create-submit" in journey, "and set one of their own"
