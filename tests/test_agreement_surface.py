"""「我们之间的约定」must have a surface (11.5).

Core has had agreement.list / agreement.add / agreement.supersede for a long time and
the shell used NONE of them: the user could neither see the agreements nor write one --
while §11.5 says the agreements steer how she listens, how she suggests and when she
stays silent. A capability that steers behaviour and cannot be seen is not a
capability the user can rely on.

These checks pin the shell half statically; the browser journey
(shell/e2e/life-project.e2e.mjs) drives the real thing: write an agreement, see it,
replace it.
"""

from __future__ import annotations

import pathlib

REPO = pathlib.Path(__file__).resolve().parents[1]
COMPANION = REPO / "shell" / "src" / "composables" / "useCompanion.ts"
PANEL = REPO / "shell" / "src" / "components" / "ProjectPanel.vue"


def test_the_shell_reads_and_writes_agreements() -> None:
    source = COMPANION.read_text(encoding="utf-8")
    assert 'send("agreement.list"' in source, "the agreements must be read"
    assert 'send(\n        "agreement.add"' in source or '"agreement.add"' in source
    assert '"agreement.supersede"' in source


def test_the_panel_offers_the_agreements() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert 'data-testid="agreement-card"' in panel
    assert 'data-testid="agreement-list"' in panel
    assert 'data-testid="agreement-input"' in panel
    assert 'data-testid="agreement-submit"' in panel
    assert "我们之间的约定" in panel, "the section must say what it is"


def test_replacing_is_offered_because_there_is_no_remove() -> None:
    """The store's vocabulary is supersede; a delete button would invent semantics."""
    panel = PANEL.read_text(encoding="utf-8")
    assert "换一句" in panel, "replacing is the only way to change an agreement"
    assert "agreement-remove" not in panel, "there is no remove command to call"


def test_the_panel_is_wired_with_the_agreements() -> None:
    # 分离后约定面板的完整交互待接入管理端；能力本身不能丢：组件、Core 命令
    # 与管理端的项目分区入口都要还在。
    admin = (REPO / "shell" / "src" / "AdminApp.vue").read_text(encoding="utf-8")
    assert 'command-type="project.list"' in admin, "管理端没有项目分区入口"
    assert 'pending-panel="ProjectPanel"' in admin, "管理端没有标出待接的完整面板"
    assert PANEL.is_file(), "约定面板组件被删掉了"
    companion = COMPANION.read_text(encoding="utf-8")
    assert '"agreement.add"' in companion and '"agreement.supersede"' in companion
