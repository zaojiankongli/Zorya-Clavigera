"""The shell must show the proposals it already answered (P-27).

Accepting or dismissing a proposal used to make the row LEAVE the panel: the decision
was recorded in the store, but the surface showed nothing afterwards. An action that
leaves no trace reads as "my answer did not matter" -- the same defect class as a goal
that vanishes when it is finished (P-23).

These checks pin the shell half statically: the list is read from Core, the decision
path re-reads instead of deleting the row locally, and the panel renders the decided
ones with a state word.
"""

from __future__ import annotations

import pathlib

REPO = pathlib.Path(__file__).resolve().parents[1]
COMPANION = REPO / "shell" / "src" / "composables" / "useCompanion.ts"
PANEL = REPO / "shell" / "src" / "components" / "InitiativesPanel.vue"
APP = REPO / "shell" / "src" / "App.vue"


def test_the_decided_list_is_read_from_core() -> None:
    source = COMPANION.read_text(encoding="utf-8")
    assert "initiativeDecided" in source, "the shell must hold the decided ones"
    assert "reply.payload.decided" in source, (
        "they come from Core -- the store is the record, not the window"
    )


def test_deciding_re_reads_instead_of_only_deleting_the_row() -> None:
    source = COMPANION.read_text(encoding="utf-8")
    decide = source.split("async function decideInitiative", 1)[1].split("\n  }", 1)[0]
    assert "refreshInitiatives()" in decide, (
        "after a decision the lists are re-read; deleting the row locally would "
        "leave the panel with no trace of what was answered"
    )


def test_the_panel_shows_the_answered_proposals() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert 'data-testid="initiative-decided"' in panel
    assert "已采纳" in panel, "the state must be a word, not a colour"
    assert "先不" in panel


def test_the_panel_is_wired_with_the_decided_list() -> None:
    app = APP.read_text(encoding="utf-8")
    assert ':decided="initiativeDecided"' in app
