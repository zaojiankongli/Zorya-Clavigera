"""桌面动作门与游戏代理的读数也要有出口：都在管理端自主页。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "shell" / "src" / "components" / "AutonomyPanel.vue"


def test_the_panel_renders_the_desktop_action_reading() -> None:
    """没有执行器与有执行器是两句话；计数直接取门自己记的那几个。"""

    panel = PANEL.read_text(encoding="utf-8")
    assert '"没有执行器"' in panel
    assert '"执行器已连接"' in panel
    assert "status.desktop.counters.applied" in panel
    assert "status.desktop.counters.needs_approval" in panel
    assert "status.desktop.counters.failed" in panel
    assert (
        '<p v-if="status.desktop" class="autonomy-hint" '
        'data-testid="autonomy-desktop">'
    ) in panel


def test_the_game_agent_line_claims_no_more_than_it_knows() -> None:
    """读数只有「有没有在跑的一局」：不许断言「没配引擎」这种它读不出的结论。"""

    panel = PANEL.read_text(encoding="utf-8")
    assert (
        '<p v-if="status.game_agent" class="autonomy-hint" '
        'data-testid="autonomy-game-agent">'
    ) in panel
    assert "这一局在跑" in panel
    assert "当前没有在跑的一局" in panel
    assert "没有配引擎" not in panel
