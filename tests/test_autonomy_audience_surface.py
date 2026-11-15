"""观众池的计数也要有出口：挡下多少条要读得出来，零项不写。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "shell" / "src" / "components" / "AutonomyPanel.vue"


def test_the_panel_renders_the_pool_summary() -> None:
    """手上多少条、累计收下多少、挡下多少，三件事同一条读数里。"""

    panel = PANEL.read_text(encoding="utf-8")
    assert (
        '<p v-if="status.audience_pool" class="autonomy-hint" '
        'data-testid="autonomy-audience-pool">'
    ) in panel
    assert "status.audience_pool.held" in panel
    assert "status.audience_pool.counters.accepted" in panel
    assert "poolDrops(status.audience_pool.counters)" in panel


def test_zero_rejections_are_not_listed() -> None:
    """一串「刷屏 0、噪声 0」读起来像噪声本身：只写非零项，全零写「无」。"""

    panel = PANEL.read_text(encoding="utf-8")
    assert "if (count > 0) parts.push" in panel
    assert 'parts.length ? parts.join("、") : "无"' in panel
    for label in ("重复", "刷屏", "噪声", "超长", "读不懂", "挤出窗口"):
        assert f'"{label}"' in panel, label
