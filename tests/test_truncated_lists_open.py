"""截断的列表要能打开（P-158）。

P-157 让被截断的列表**说**自己是截断的 ✓（「还有 N 个」「只显示了最近 20 版」✓），但那是**死路** ✗：
一句「还有 3 个」而没有打开它的办法 ✓，只比不吭声好一点 ✓。

这一片把「说」变成「能做」✓：

- 兴趣与「她今天」的「还有 N」变成一个**按钮** ✓，点开显示全部 ✓、并变成「收起」✓；
- 身份历史的窗口满了可以「看更早的版本」✓ → 把读的 `limit` 从 20 抬到 100 ✓
  （**一次放宽，不是分页** ✓：人一条自己的历史只读一遍 ✓）；
- 显示条数的数字**仍然只有一处定义** ✓
  （`IDENTITY_WINDOW` / `IDENTITY_WINDOW_WIDE` ✓，切片与文案同源 ✓）。

本文件钉住：

- 两个「还有 N」是**按钮**且有展开/收起的对应 testid ✓；
- 展开后 `v-for` 不再切片 ✓（展开 = 不切片 ✓，不是再算一个更大的数字 ✓）；
- 身份历史有「看更早的版本」✓ 且 `limit` 用 `identityLimit` ✓；
- 窗口已放宽后，那句「只显示了最近 N 版」引用的是**当前的** N ✓。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "shell" / "src" / "components" / "CompanionLifeCard.vue"
PANEL = ROOT / "shell" / "src" / "components" / "SettingsPanel.vue"


def test_the_two_counts_are_buttons_that_open_the_rest() -> None:
    card = CARD.read_text(encoding="utf-8")
    for testid in (
        'data-testid="life-today-more"'
        'data-testid="life-today-less"'
        'data-testid="life-interests-more"'
        'data-testid="life-interests-less"'
    ):
        assert testid in card, testid
    assert "showAllInterests = true" in card
    assert "showAllToday = true" in card


def test_opening_means_not_slicing() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert "showAllInterests ? life.interests : life.interests.slice(0, 4)" in card
    assert "showAllToday ? life.today : life.today.slice(0, 3)" in card


def test_the_identity_history_can_widen_its_window() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert "const IDENTITY_WINDOW_WIDE = 100;" in panel
    assert 'data-testid="identity-show-older"' in panel
    assert "identityShowOlder = true; loadIdentityHistory()" in panel
    assert "{ limit: identityLimit.value }" in panel, (
        "the read must use the current window, not the fixed 20"
    )
    # P-219: the guess-based sentence is gone; the fact-based line quotes the same
    # window, so the assertion moves to it instead of vanishing.
    assert "显示 {{ identityHistory.length }} 版" in panel, (
        "the line must describe the list that was actually read"
    )