# 管理端的「看上下文」要按命中自带的对话去取，而不是按「当前对话」。
#
# 主窗只有一个对话上下文，所以 store 的 loadAround(seq, size) 够用。管理端是
# 另一扇窗、没有当前对话，命中里带着 conversation_id 才能取到正确的几行。
# 「跳到对话」要挪的是主窗的聊天视图：拿不到 jumpToMessage 的界面不该渲染
# 一个点了没反应的按钮。
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "shell" / "src" / "components" / "SettingsPanel.vue"
ADMIN = ROOT / "shell" / "src" / "AdminApp.vue"


def test_the_panel_passes_the_hits_conversation_to_the_window_read() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert "hit.conversation_id" in panel, "命中自带的对话 id 要传给取上下文的那次调用"
    assert "loadAround?: (" in panel


def test_the_admin_page_fetches_context_by_that_conversation() -> None:
    admin = ADMIN.read_text(encoding="utf-8")
    assert "const loadAround = async" in admin, "管理端没有按命中对话取上下文的实现"
    assert "conversation_id: conversationId" in admin
    assert ':load-around="loadAround"' in admin, "两个模式的面板都要拿到它"


def test_no_button_is_rendered_when_it_cannot_jump() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert 'v-if="props.jumpToMessage"' in panel, (
        "拿不到 jumpToMessage 的界面（管理端）不该出现一个点了没反应的按钮"
    )
