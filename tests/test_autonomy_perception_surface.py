"""画面感知的读数要有出口：管理端自主页把它画出来，三种状态分开。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "shell" / "src" / "components" / "AutonomyPanel.vue"


def test_the_panel_renders_the_perception_reading() -> None:
    """读数在线上暴露了却没有出口，就等于没有：这里钉住三个分支都画出来。"""

    panel = PANEL.read_text(encoding="utf-8")
    assert (
        '<p v-if="status.perception" class="autonomy-hint" '
        'data-testid="autonomy-perception">'
    ) in panel
    assert 'v-if="!status.perception.available"' in panel
    assert "没有可抓屏的执行器" in panel
    assert "status.perception.counters.captures" in panel
    assert "status.perception.last_error" in panel


def test_the_reading_codes_are_not_printed_raw() -> None:
    """Core 的 snake_case 码要先翻成中文，只有认不出来的才带「未知原因」标出来。"""

    panel = PANEL.read_text(encoding="utf-8")
    for code in (
        "no_desktop_executor",
        "no_image_in_result",
        "image_not_base64",
        "executor_timeout",
        "executor_disconnected",
        "unavailable",
        "channel_busy",
    ):
        assert f"    {code}:" in panel, code
    assert 'code.startsWith("vision:")' in panel
    assert "描述画面失败" in panel
    assert "未知原因" in panel
