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
ADMIN_DATA = REPO / "shell" / "src" / "admin" / "useAdminProjects.ts"
PANEL = REPO / "shell" / "src" / "components" / "ProjectPanel.vue"


def test_the_shell_reads_and_writes_agreements() -> None:
    source = ADMIN_DATA.read_text(encoding="utf-8")
    for command in ("agreement.list", "agreement.add", "agreement.supersede"):
        assert f'"{command}"' in source, f"the admin window never sends {command}"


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


def test_the_panel_is_mounted_and_wired_in_the_admin_app() -> None:
    """约定面板在管理端真实挂载；约定命令与「证据来源会话」都接上了。"""

    admin = (REPO / "shell" / "src" / "AdminApp.vue").read_text(encoding="utf-8")
    assert "import ProjectPanel" in admin, "约定面板没有在管理端挂载"
    assert 'data-admin-panel="ProjectPanel"' in admin, "管理端没有项目面板的内容块"
    assert 'pending-panel="ProjectPanel"' not in admin, "待接占位又回来了"
    assert 'data-admin-evidence-conversation' in admin, "管理端没有证据来源会话选择器"
    assert "useAdminProjects" in admin, "面板的数据层没有接上"
    data = (REPO / "shell" / "src" / "admin" / "useAdminProjects.ts").read_text(encoding="utf-8")
    for command in ("agreement.list", "agreement.add", "agreement.supersede"):
        assert f'"{command}"' in data, f"管理端没有调用 {command}"
    assert '"conversation.list"' in data
    assert PANEL.is_file(), "约定面板组件被删掉了"
    # 约定状态只在一个地方：主窗组合式已经把这套读写交给管理端了。
    companion = COMPANION.read_text(encoding="utf-8")
    for command in ("agreement.list", "agreement.add", "agreement.supersede"):
        assert f'"{command}"' not in companion, (
            f"主窗组合式还在调用 {command}：约定面板的数据层应该只在管理端"
        )

def test_a_failed_conversation_read_is_reported_next_to_the_picker() -> None:
    """选不到会话就跑不了步骤：空选择器会被读成「你没有会话」，读失败要说出来。"""

    source = ADMIN_DATA.read_text(encoding="utf-8")
    start = source.index("async function refreshConversations")
    end = source.index("async function ", start + 1)
    block = source[start:end]
    assert "conversationsError.value =" in block, "读失败没有写进错误位"
    assert "会话清单读取失败" in block, "读失败没有提示内容"
    app = (REPO / "shell" / "src" / "AdminApp.vue").read_text(encoding="utf-8")
    assert "data-admin-conversations-error" in app, "提示没有渲染的位置"
