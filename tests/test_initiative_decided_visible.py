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


ADMIN_DATA = REPO / "shell" / "src" / "admin" / "useAdminInitiatives.ts"


def test_the_decided_list_is_read_from_core() -> None:
    source = ADMIN_DATA.read_text(encoding="utf-8")
    assert "const decided = ref<InitiativeCandidate[]>([]);" in source, (
        "管理端必须持有已回答的那些"
    )
    assert "payload.decided" in source, (
        "they come from Core -- the store is the record, not the window"
    )


def test_the_admin_page_hears_the_surface_broadcast() -> None:
    """心跳提出的候选是一条广播，不是任何一次请求的应答。

    管理端不订阅的话，这一页永远停在加载时的那份：人在这扇窗里看不见她刚提出的
    那件事。
    """

    bridge = (REPO / "shell" / "src" / "lib" / "adminBridge.ts").read_text(encoding="utf-8")
    assert "onEvent(handler" in bridge, "bridge 没有事件的入口"
    assert "eventHandlers" in bridge and "if (!id) {" in bridge, (
        "没有 reply_to 的推定事件要分给订阅者"
    )
    source = ADMIN_DATA.read_text(encoding="utf-8")
    assert '"initiative.surface"' in source, "数据层没有订阅那条广播"
    admin = (REPO / "shell" / "src" / "AdminApp.vue").read_text(encoding="utf-8")
    assert "session.bridge.onEvent" in admin, "页面没有把事件的入口交给数据层"


def test_deciding_re_reads_instead_of_only_deleting_the_row() -> None:
    source = ADMIN_DATA.read_text(encoding="utf-8")
    decide = source.split("async function decide", 1)[1].split("\n  }", 1)[0]
    assert "await refresh()" in decide, (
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
    assert "decided" in data, "管理端没有持有已回答的那些"
    # 已回答的那份只在管理端持有：主窗组合式里只剩计算浮窗气泡所需的部分。
    companion = COMPANION.read_text(encoding="utf-8")
    assert "initiativeDecided" not in companion, (
        "主窗组合式又长出了已回答列表：它应该只在管理端"
    )
