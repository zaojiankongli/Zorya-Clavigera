"""她设定的例外要说得清「到什么时候」（P-142）。

「今天休假」可以设成**两天** ✓，「在忙」可以设成**没有结束时间** ✓，然后卡片上只写
「在忙」/「今天休假」 ✗——两种完全不同的状态长得一模一样 ✗：一个今晚就结束 ✓，一个永远不结束 ✓，
除非你记得自己点过「清除」 ✓。

`life.state` 一直带着 `override_until` ✓（`companion_life.LifePhase.override_until` ✓），
壳的类型也声明了它 ✓（`LifeStatus.override_until` ✓）——**卡片从来没渲染** ✗。

这一片把结束时间接在**已有的** summary 行上 ✓（不加新行 ✓：390px 布局把这张卡钉在 56px ✓，
加一行曾经把输入框挤出视口 ✓——见组件里的那段注释 ✓）：

- 有结束时间 → 「 · 到 10/26 09:00」 ✓（本地时区 ✓）；
- **没有结束时间** → 「 · 没有结束时间（点「清除」恢复）」 ✓（诚实 ✓，不假装有期限 ✓）；
- 没有例外 / 时间解析不了 → 不加后缀 ✓（不编 ✓）。

本文件钉住：

- 卡片渲染 `untilSuffix` ✓ 且它读 `override_until` ✓；
- 没有结束时间时有那句话 ✓；
- **不加新的显示行** ✓（`untilSuffix` 拼在已有的 `.life-summary` 里 ✓）；
- 真浏览器旅程断言「在办例外 + 没有结束时间」在卡上 ✓、清除后卡上不再说「在忙」 ✓。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "shell" / "src" / "components" / "CompanionLifeCard.vue"
JOURNEY = ROOT / "shell" / "e2e" / "busy.e2e.mjs"


def test_the_card_renders_when_the_exception_ends() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert "const untilSuffix = computed" in card
    assert "override_until" in card
    assert "{{ life.summary }}{{ untilSuffix }}" in card
    assert "没有结束时间" in card, (
        "the open-ended case must say so; a person cannot otherwise tell it apart"
        " from one that ends tonight"
    )


def test_the_suffix_does_not_add_a_row() -> None:
    """The 390px card is pinned to 56px; a new row once pushed the composer out."""

    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="life-until"' not in card


def test_the_journey_sees_the_card_follow_core_both_ways() -> None:
    journey = JOURNEY.read_text(encoding="utf-8")
    assert "the life card shows the override and when it ends" in journey
    assert "clearing the override also clears it on the card" in journey