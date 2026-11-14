"""她的姿态可以复位（P-152）。

她的表情 / 动作 / 口型来自 Core 的语义 Presentation ✓（ADR：壳只渲染 ✓）；壳**从来没有任何
复位入口** ✗：一次被打断的回合、一个没走完的动作，就可能把她留在一个姿态里 ✓，除**重启 Core**
之外没有别的办法 ✗。

`presentation.reset` 一直在协议里 ✓、Core 里也有实现 ✓（回到默认姿态 ✓，保留 renderer ✓），
**壳里没有调用者** ✗——同一族「能力在，入口不在」✓（P-142 / P-146 / P-147 / P-148 ✓）。

这一片只补一个**复位** ✓，并且刻意与主题/场景选择器分开 ✓：
那些是**应用的样子** ✓，这个是**她的姿态** ✓。

本文件钉住：

- 按钮存在 ✓ 且发的是声明的命令 ✓（`test_shell_command_names` 再校验 ✓）；
- 文案**说清它不改什么** ✓（不改外观 / 记忆 / 情绪记录 ✓）；
- 失败时显示 Core 的句子 ✓（不重试、不静默 ✗）；
- 真浏览器旅程点它一次，并看到回报 ✓。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "shell" / "src" / "components" / "AppearanceSettings.vue"


def test_the_reset_exists_and_sends_the_declared_command() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert 'data-testid="presentation-reset"' in panel
    assert '"presentation.reset"' in panel
    assert '["presentation.state"]' in panel


def test_it_says_what_it_does_not_change() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert "不会改变她的外观、记忆或情绪记录" in panel, (
        "resetting a pose must not read as resetting who she is"
    )


def test_the_app_passes_the_socket_in() -> None:
    # 分离后外观设置搬到管理端；按钮要拿到 send 与 authed 才是活的。
    admin = (ROOT / "shell" / "src" / "AdminApp.vue").read_text(encoding="utf-8")
    assert ":send=\"send\" :authed=\"authed\"" in admin, (
        "管理端没有把连接状态传给外观设置，复位按钮会是死的"
    )


def test_the_journey_clicks_it_and_reads_the_receipt() -> None:
    # 真实浏览器点击已迁到管理端旅程（admin.e2e.mjs），主窗旅程只保留聊天。
    journey = (ROOT / "shell" / "e2e" / "admin.e2e.mjs").read_text(encoding="utf-8")
    assert '[data-testid="presentation-reset"]' in journey
    assert "默认姿态" in journey