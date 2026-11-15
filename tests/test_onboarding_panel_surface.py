"""首次见面那块面板：跳过昵称也要往前走，失败要显示、忙时按钮要禁用。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "shell" / "src" / "components" / "OnboardingPanel.vue"


def test_skipping_the_nickname_also_acknowledges_capabilities() -> None:
    """跳过昵称也要确认能力：否则状态停在 vault_ready，面板停在第 2 步不动。"""

    panel = PANEL.read_text(encoding="utf-8")
    assert 'if (!skip) await props.send("onboarding.ack_capabilities");' not in panel, (
        "确认能力被绑在「没跳过」分支里，跳过那条路就走不下去了"
    )
    skip_at = panel.index('"onboarding.skip_nickname"')
    ack_at = panel.index('props.send("onboarding.ack_capabilities")')
    assert skip_at < ack_at, "确认能力要放在两条昵称分支之后"


def test_the_wizard_shows_failures_and_disables_buttons_while_busy() -> None:
    """失败写在错误行里、不本地推进；忙时每个主按钮都禁用。"""

    panel = PANEL.read_text(encoding="utf-8")
    assert 'v-if="error" class="error" role="alert"' in panel
    assert "error.value = errorSentence(e)" in panel
    assert panel.count(':disabled="busy') >= 3
    assert "step.value" in panel, "步骤由快照推出来，不在本地递增"
