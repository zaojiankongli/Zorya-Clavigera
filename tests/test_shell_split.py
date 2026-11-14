from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
from node_runtime import find_node

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell"
SRC = SHELL / "src"
COMPONENTS = SRC / "components"
APP = SRC / "App.vue"

# 管理视图的七个分支，交互端分离后不再渲染。
MANAGEMENT_VIEWS = (
    "channels",
    "projects",
    "copresence",
    "initiatives",
    "skills",
    "memory",
    "settings",
)
# 只在管理视图容器里出现的面板组件名。
MANAGEMENT_PANELS = (
    "ChannelsPanel",
    "ProjectPanel",
    "CoPresencePanel",
    "InitiativesPanel",
    "SkillsPanel",
    "SettingsPanel",
)
UNLOCK_HOOKS = (
    "vault-unlock-screen",
    "vault-unlock-password",
    "vault-unlock-submit",
)
CHAT_SURFACES = ("ChatPane", "composer", "send-button")
# 管理端分区 id，交互端用 #appearance 定位到外观分区。
ADMIN_SECTIONS = (
    "overview",
    "channels",
    "models",
    "memory",
    "autonomy",
    "broadcast",
    "appearance",
    "system",
)
# 管理端复用的内容块，也是钩子账本扫描的源码文件，一律不得删除。
SHARED_COMPONENTS = (
    "ChannelsPanel.vue",
    "ProjectPanel.vue",
    "CoPresencePanel.vue",
    "InitiativesPanel.vue",
    "SkillsPanel.vue",
    "SettingsPanel.vue",
    "VaultPanel.vue",
    "AppearanceSettings.vue",
    "AudioSettings.vue",
    "ProviderConfig.vue",
    "AutonomyPanel.vue",
    "ChatPane.vue",
)


def test_interactive_app_drops_management_views() -> None:
    app = APP.read_text(encoding="utf-8")
    assert 'class="detail-scroll"' not in app, "管理视图容器仍留在交互端"
    for view in MANAGEMENT_VIEWS:
        assert not re.search(rf"view\s*===\s*['\"]{view}['\"]", app), f"{view} 仍被渲染"
    for panel in MANAGEMENT_PANELS:
        assert panel not in app, f"{panel} 仍出现在交互端"


def test_interactive_app_keeps_overlay_and_unlock() -> None:
    app = APP.read_text(encoding="utf-8")
    assert 'data-testid="open-stream-overlay"' in app
    assert "toggleOverlayWindow" in app
    assert "vault-unlock-screen" in app
    for hook in UNLOCK_HOOKS:
        assert f'data-testid="{hook}"' in app, f"{hook} 钩子丢失"


def test_interactive_app_opens_admin_page() -> None:
    app = APP.read_text(encoding="utf-8")
    # Vue 模板里 ref 会自动展开，源码可能写成 status?.ready?.port。
    assert re.search(r"ready\s*\??\.\s*port", app) is not None
    # 地址拼接与打开方式都在 systemBrowser 里，主窗只传端口与分区名。
    assert "openAdminPageInBrowser" in app, "管理端没有走 systemBrowser 封装"
    assert "window.open" not in app, "主窗不许直接调用 window.open"
    assert "adminOpenError" in app, "打开失败没有任何反馈途径"
    assert 'openAdminPage("appearance")' in app, "外观入口没有指定分区"


def test_system_browser_module_covers_both_runtimes() -> None:
    module = (SRC / "lib" / "systemBrowser.ts").read_text(encoding="utf-8")
    assert "__TAURI_INTERNALS__" in module
    assert "window.open" in module, "浏览器路径仍然需要 window.open"
    assert "adminPageUrl" in module, "地址拼接要能单独测"
    # Tauri 侧开壳自己的窗口：WebView 不实现 window.open，而从壳进程派生系统浏览器
    # 在这台机器上三种方式都失败（见 admin-browser-e2e 报告）。
    assert "WebviewWindow" in module, "没有创建管理端窗口"
    assert 'ADMIN_WINDOW_LABEL = "admin"' in module
    shell = (ROOT / "shell" / "src-tauri" / "src" / "lib.rs").read_text(encoding="utf-8")
    assert "open_admin_page" not in shell, "已删除的壳命令又回来了"


def test_the_system_browser_branch_check() -> None:
    """两条打开路径用真实模块跑：Tauri 走 opener 插件，浏览器走 window.open。"""

    node = find_node()
    if node is None:
        pytest.skip("node is not on PATH; the system browser check needs it")
    result = subprocess.run(
        [node, str(SHELL / "e2e" / "systemBrowser.test.mjs")],
        cwd=SHELL,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, (
        "系统浏览器两条分支被破坏:\n"
        f"stdout: {result.stdout[-2000:]}\nstderr: {result.stderr[-2000:]}"
    )
    assert "SYSTEM_BROWSER_OK" in result.stdout


def test_shared_panels_remain_for_admin_reuse() -> None:
    # 文件存在还不够：面板被清成空壳时管理端接上去也没有内容可显示。
    for name in SHARED_COMPONENTS:
        source = (COMPONENTS / name).read_text(encoding="utf-8")
        assert "<template>" in source, f"{name} 没有模板"
        assert "<script setup" in source, f"{name} 没有脚本"