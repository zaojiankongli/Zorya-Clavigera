"""在场页的两个入口要真的把人送到管理端对应分区，不能点了没反应。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "shell" / "src" / "App.vue"
SCENE = ROOT / "shell" / "src" / "components" / "PresenceScene.vue"


def test_the_presence_entries_open_the_admin_sections() -> None:
    """共处与记忆的面板在管理端：导航要把人送过去，而不是收敛成不存在的视图。"""

    app = APP.read_text(encoding="utf-8")
    assert 'if (id === "copresence")' in app
    assert 'openAdminPage("broadcast")' in app
    assert 'if (id === "memory")' in app
    assert 'openAdminPage("memory")' in app
    scene = SCENE.read_text(encoding="utf-8")
    assert "emit('navigate', 'copresence')" in scene
    assert "emit('navigate', 'memory')" in scene
