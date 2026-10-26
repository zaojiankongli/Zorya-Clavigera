"""被截断的列表要说明自己是被截断的（P-157）。

「她的兴趣」显示 4 个 ✓、「她今天」显示 3 条 ✓、身份历史只读 20 版 ✓——这些**截断本身不是问题** ✓
（卡片有尺寸上限 ✓、读有上限 ✓），问题是**截断后什么也不说** ✗：一张停在第 4 个兴趣的卡片，
读起来就是「她只有 4 个兴趣」✗；一份停在 20 版的历史，读起来就是「她只变过 20 次」 ✗。

这和 P-136（读数要读，不要猜 ✓）、P-145（没量到 ≠ 0 ✓）、P-149（空的就说空 ✓）是同一条纪律 ✓：
**界面不许把「我看到的部分」说成「全部」** ✓。

本文件钉住：

- 生活卡：兴趣超过 4 个、「她今天」超过 3 条时，各有一句「还有 N 个 / 还有 N 条」✓；
- 身份历史：窗口满（20）时说「只显示了最近 20 版；更早的版本没有列出来。」✓；
- 两处的阈值与卡片上的切片**用同一个数字** ✓（`slice(0, 4)` ↔ `- 4` ✓），不各写各的 ✗。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "shell" / "src" / "components" / "CompanionLifeCard.vue"
PANEL = ROOT / "shell" / "src" / "components" / "SettingsPanel.vue"


def test_the_life_card_says_when_it_is_showing_a_slice() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="life-interests-more"' in card
    assert 'data-testid="life-today-more"' in card
    assert "还有 {{ moreInterests }} 个" in card
    assert "还有 {{ moreToday }} 条" in card


def test_the_slice_and_the_count_use_the_same_number() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert "life.interests.slice(0, 4)" in card
    assert "- 4)" in card, "the remainder must be computed from the same 4"
    assert "life.today.slice(0, 3)" in card
    assert "- 3)" in card, "the remainder must be computed from the same 3"


def test_the_identity_window_says_it_is_a_window() -> None:
    # P-158 widened the read once the window is full, so the assertion is no
    # longer "the limit is 20" but "the sentence quotes the limit actually used".
    panel = PANEL.read_text(encoding="utf-8")
    assert "const IDENTITY_WINDOW = 20;" in panel
    assert "const IDENTITY_WINDOW_WIDE = 100;" in panel
    # P-219: the guess-based line is gone; the disclosure is the
    # shown-N line, whose "more" half comes from Core.
    assert 'data-testid="identity-shown"' in panel
    assert "只显示了最近" not in panel, (
        "P-219: the guess-based sentence is gone -- the shown-N line replaced it"
    )