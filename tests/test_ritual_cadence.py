"""两个仪式要分得清（P-83）。

卡上列着「你们定过的仪式」 ✓。P-82 之后那一行写的是**当地的时间** ✓（日期 + 几点 ✓），
**但没写它多久来一次** ✓——于是「每天早安」与「每周复盘」**在卡上长得一模一样** ✓。

这一片：把**多久来一次**也写在那一行上 ✓（每天 ✓ / 每周 ✓）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CARD = REPO / "shell" / "src" / "components" / "RitualsCard.vue"


def _card() -> str:
    return CARD.read_text(encoding="utf-8")


def test_the_cadence_is_on_the_card() -> None:
    """Two different promises must not look the same on the card."""
    card = _card()
    assert "function cadence(" in card, "how often it comes round"
    assert "每天" in card and "每周" in card, "in the words the person uses"
    assert "cadence(item.schedule_hint)" in card, "and the card uses it"
