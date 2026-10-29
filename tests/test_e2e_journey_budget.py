"""A journey that checks everything once has a size budget (P-361).

`ui.e2e.mjs` is the journey for "the shell works at all": onboarding, chat, the presence
row, the diary, the private space, identity history, gateway errors. Two slices in a row
noted that it "is becoming the journey that checks a bit of everything" and that the next
change should consider splitting it -- and two slices in a row added to it instead, because
noting a problem in a boundary paragraph costs nothing while splitting a 900-line journey
is real work.

This is the cheap half of that decision: the file may not GROW without somebody looking.
Adding a check now means either moving another group out, or raising the budget on purpose
with a sentence saying why. Neither is enforced by taste; both are enforced here.
"""

from __future__ import annotations

from pathlib import Path

E2E = Path(__file__).resolve().parent.parent / "shell" / "e2e"
STEP_CALL = 'step("'

#: Measured 2026-10-29, the day the diary and skills additions were moved out of it.
#: The runtime printed 32 steps for this file, a slightly lower number than the call
#: sites counted here: some steps live inside branches.
BUDGET = 36


def test_the_journey_that_checks_everything_does_not_grow() -> None:
    """Growth here must be a decision, not an accident."""

    text = (E2E / "ui.e2e.mjs").read_text(encoding="utf-8")
    calls = text.count(STEP_CALL)

    assert calls <= BUDGET, (
        f"ui.e2e.mjs now has {calls} step() calls (budget {BUDGET}). This journey is the"
        " 'the shell works at all' smoke and it is already the one that checks a bit of"
        " everything: every group added here makes a failure harder to attribute. Move a"
        " cohesive group into its own journey (the browserless ones are cheapest), or raise"
        " BUDGET on purpose and say why in docs/compose/spec/ui-e2e-budget-20261029.md."
    )
    # A budget that drifts downward silently would be fine, but one that is far above the
    # real number is a stale pin -- it would allow growth without anybody noticing.
    assert calls > BUDGET - 8, (
        f"ui.e2e.mjs dropped to {calls} step() calls but the budget still says {BUDGET}."
        " Lower it, or the pin stops pinning."
    )
