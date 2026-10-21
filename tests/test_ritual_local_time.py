"""仪式的时刻要看得见（P-82）。

「每天早安」是关于**几点**的承诺 ✓。P-75 之后定一个仪式可以选几点 ✓、也可以改 ✓，但那张卡
**只显示日期** ✓——「2026-10-22」 ✓。于是**没有人能看出**那个时刻还在不在九点 ✓：
链条是「上一次 + 一整个周期」✓（**绝对时刻** ✓），所以跨过一次夏令时／换一次时区，它**会漂** ✓。

这一片先把那一刻**显示出来** ✓：

- 卡上写的是**本机当地的时间** ✓（「2026-10-22 09:00」 ✓），不是 UTC ✓；
- **改**那个表单**先填上现在真实的那个点** ✓（不是空着 ✓）。

**漂移本身还没有修** ✓（那要按当地时区算下一个时刻 ✓，而这台机器上的 Python 拿不到带夏令时
规则的本地时区对象 ✓，**验不了** ✓）——但**至少它现在是看得见的** ✓。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CARD = REPO / "shell" / "src" / "components" / "RitualsCard.vue"


def _card() -> str:
    return CARD.read_text(encoding="utf-8")


def test_the_card_shows_the_hour_it_comes_round() -> None:
    """A date alone cannot show that the morning promise is still kept."""
    card = _card()
    assert "function localTime(" in card, "the local hour of the moment"
    assert "function whenText(" in card, "the day and the hour together"
    assert "{{ whenText(item.scheduled_for) }}" in card, "and the card uses it"


def test_the_edit_form_starts_from_the_truth() -> None:
    """An empty box is not an answer: the form must start at the real hour."""
    card = _card()
    assert "editAt.value = localTime(item.scheduled_for);" in card
