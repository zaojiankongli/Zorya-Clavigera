"""不许留下两句会打架的说明（P-219）。

P-218 给版本历史加了一句**基于事实**的「还有更早的没列出」，但**没有删掉旧的**那句基于猜测的
「只显示了最近 20 版」。于是恰好 20 版时，面板会同时说「还有更早的」和「没有更早的」——
**两句话互相矛盾，比只有一句不准更糟**。

这一片：删掉旧的（连同喂给它的 `identityWindowFull` 计算），并把两处引用它的门改钉**新契约**。

另外记住一条更一般的规则：**新的诚实说法落地时，旧的猜测说法必须同时消失**。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "shell" / "src" / "components" / "SettingsPanel.vue"


def test_the_guess_based_line_is_gone() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert "identityWindowFull" not in panel, (
        "the length>=limit guess has no reader any more -- keeping it invites the old line back"
    )
    assert "只显示了最近" not in panel, (
        "two disclosures that can disagree is worse than one that is merely imprecise"
    )
    assert 'data-testid="identity-window-full"' not in panel


def test_the_fact_based_line_survives() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert 'data-testid="identity-shown"' in panel
    assert "显示 {{ identityHistory.length }} 版" in panel
    assert '<span v-if="identityMore">' in panel, (
        "the \"more\" half must come from Core, not from the list length"
    )

def test_the_offer_to_read_more_follows_the_fact() -> None:
    """P-224: the button used to appear whenever the list looked full."""

    panel = PANEL.read_text(encoding="utf-8")
    assert '<p v-if="identityMore && !identityShowOlder"' in panel
    assert "identityHistory.length >= IDENTITY_WINDOW && !identityShowOlder" not in panel, (
        "list length is a guess, not a fact about whether Core has more"
    )
