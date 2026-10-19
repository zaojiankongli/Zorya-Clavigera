"""After accepting a proposal, the panel must say what happened next (P-28).

The proposal carries the project_id / next_step_id it is about, and Core reports the
phase of recent steps. So the panel can say 「已采纳 · 还在等时机」 and then 「已开始做 ·
执行中」 -- instead of the decision being the end of the story (the step itself is
visible only in the projects panel, where the user has no reason to look).

These checks pin the shell half statically; the render is not covered by a browser
journey because building a real candidate needs the autonomy layer to produce one.
"""

from __future__ import annotations

import pathlib

REPO = pathlib.Path(__file__).resolve().parents[1]
PANEL = REPO / "shell" / "src" / "components" / "InitiativesPanel.vue"
APP = REPO / "shell" / "src" / "App.vue"
COMPANION = REPO / "shell" / "src" / "composables" / "useCompanion.ts"


def test_the_panel_links_the_step_the_proposal_is_about() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert "linkedStep" in panel, "the panel must find the step the proposal is about"
    assert "next_step_id" in panel, "matched by the step id the proposal carries"
    assert "project_id" in panel, "or by the project it belongs to"


def test_the_follow_up_says_something_in_both_states() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert "followUpText" in panel
    assert "已采纳" in panel and "先不" in panel, (
        "the two decisions must read differently"
    )
    assert "还在等时机" in panel, (
        "an accepted proposal with no step yet must say so, not nothing"
    )
    assert "已开始做" in panel, "and once the step exists, the panel must say so"


def test_the_steps_are_wired_into_the_panel() -> None:
    app = APP.read_text(encoding="utf-8")
    assert ':steps="recentSteps"' in app, (
        "the panel needs the recent steps Core reports"
    )
    companion = COMPANION.read_text(encoding="utf-8")
    assert "payload?: { project_id?: string; next_step_id?: string" in companion, (
        "the candidate type must carry the payload the proposal refers to"
    )
