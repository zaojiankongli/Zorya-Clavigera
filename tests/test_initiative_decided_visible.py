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


def test_the_initiatives_panel_is_mounted_and_wired_in_the_admin_app() -> None:
    """主动提议面板在管理端真实挂载，数据走同一条 bridge，占位不再回来。"""

    admin = (REPO / "shell" / "src" / "AdminApp.vue").read_text(encoding="utf-8")
    assert "import InitiativesPanel" in admin, "面板没有在管理端挂载，用户点不到它"
    assert 'data-admin-panel="InitiativesPanel"' in admin, "管理端没有主动提议的内容块"
    assert 'pending-panel="InitiativesPanel"' not in admin, "待接占位又回来了"
    assert "useAdminInitiatives" in admin, "面板的数据层没有接上"
    data = (REPO / "shell" / "src" / "admin" / "useAdminInitiatives.ts").read_text(
        encoding="utf-8"
    )
    for command in ("initiative.list", "initiative.arbitrate", "initiative.decide"):
        assert f'"{command}"' in data, f"管理端没有调用 {command}"
    assert '"initiative.mode.set"' in data
    assert PANEL.is_file(), "主动提议面板组件被删掉了"
    assert "initiativeDecided" in COMPANION.read_text(encoding="utf-8")
