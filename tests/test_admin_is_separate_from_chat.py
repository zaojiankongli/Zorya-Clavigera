"""规格 §5：管理面板与伴侣交流分开，日常对话不承担配置工作。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SHELL = REPO / "shell" / "src"


def test_the_settings_panel_lives_in_the_admin_shell() -> None:
    """设置面板挂在管理壳里，不在对话窗口里。"""

    admin = (SHELL / "AdminApp.vue").read_text(encoding="utf-8")
    assert "import SettingsPanel from" in admin
    assert "<SettingsPanel" in admin

    app = (SHELL / "App.vue").read_text(encoding="utf-8")
    assert "SettingsPanel" not in app, "对话窗口里挂了设置面板"


def test_the_chat_pane_has_no_configuration_controls() -> None:
    """对话面板里没有 Provider、模型或预算这类配置控件。"""

    pane = (SHELL / "components" / "ChatPane.vue").read_text(encoding="utf-8")
    for word in ("api_key", "API_KEY", "provider", "model_profile", "budget"):
        assert word not in pane, f"对话面板里出现了配置控件：{word}"


def test_the_admin_shell_is_a_separate_window_entry() -> None:
    """管理壳是单独的入口页面，不是对话窗口里的一个分栏。"""

    admin = (SHELL / "AdminApp.vue").read_text(encoding="utf-8")
    assert "data-admin-panel" in admin
    assert (SHELL / "admin" / "sections.ts").exists()
