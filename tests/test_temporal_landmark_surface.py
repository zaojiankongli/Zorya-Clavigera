"""你记下的里程碑，壳上也得看得见、记得下（P-69）。

temporal-rituals §7：「两个人一起经历过的事」。

P-68 补了「**她接得到**」那一半 ✓：提示里带着那些里程碑 ✓。但**壳上一次都没露过面** ✓——
`shell/` 里一处 `temporal` 都没有 ✓（又是 P-19 那个形状 ✓）：那一行被写下、然后**没有任何人读** ✓。
Core 那两个命令（`temporal.landmark.add` ✓ / `temporal.landmark.list` ✓）**早就有** ✓，只是没有人
从界面发过它们 ✓。

这一片补上壳那一半：

- 一张「**你们一起经历过的事**」的卡 ✓：列出来 ✓，还能**记一条** ✓；
- 卡**不因为空就消失** ✓——空的时候它就是记第一条的地方 ✓（与梗那张卡**不同** ✓：那张卡
  没有东西时藏起来是对的 ✓，因为它**没有输入框** ✓）；
- **不替她庆祝** ✓（§7 ✓）：卡上不写「庆祝」 ✓，写的是「一起经历过的事」 ✓。

本文件钉住：

- 空的时候卡**也在** ✓（那正是记第一条的地方 ✓）；
- 记下来的**就是你说的那句话** ✓（不是某句套话的形式 ✓）；
- 卡上**不写庆祝** ✓（§7 ✓）；
- 壳**真的发那两个命令** ✓（不是界面上画的一个框 ✓）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

from sora.presence.temporal import TemporalRitualStore

REPO = Path(__file__).resolve().parents[1]
CARD = REPO / "shell" / "src" / "components" / "LandmarksCard.vue"
MEME_CARD = REPO / "shell" / "src" / "components" / "CultureMemesCard.vue"
COMPOSABLE = REPO / "shell" / "src" / "composables" / "useCompanion.ts"


def _section_tag(card: str, testid: str) -> str:
    """The opening tag of the element that carries this testid."""
    for line in card.splitlines():
        needle = f'data-testid="{testid}"'
        if needle in line:
            return line[line.rfind("<", 0, line.index(needle)) :].strip()
    raise AssertionError(f"{testid} is not in the card")


def test_the_card_is_there_even_when_it_is_empty() -> None:
    """An empty card that hides is a card you can never fill.

    The meme card hides itself when there is nothing -- right for it, because
    it has no form. The landmarks card IS the form, so it must stay.
    """
    card = CARD.read_text(encoding="utf-8")
    tag = _section_tag(card, "temporal-landmarks")
    assert "v-if" not in tag, "the card must not vanish when it is empty"
    assert 'data-testid="temporal-landmark-input"' in card
    assert 'data-testid="temporal-landmark-add"' in card

    # The contrast, as a positive control: the meme card DOES hide itself.
    meme_tag = _section_tag(MEME_CARD.read_text(encoding="utf-8"), "culture-memes")
    assert "v-if" in meme_tag, "the meme card is the one that hides"


def test_the_card_lists_what_core_says() -> None:
    """The label is what the person wrote; the day is what Core stamped."""
    card = CARD.read_text(encoding="utf-8")
    assert "item.label" in card
    assert "occurred_at" in card
    assert 'data-testid="temporal-landmark"' in card


def test_the_card_does_not_claim_a_celebration() -> None:
    """§7: a landmark is not automatically a celebration."""
    card = CARD.read_text(encoding="utf-8")
    assert "庆祝" not in card
    assert "你们一起经历过的事" in card


def test_the_shell_really_sends_the_two_commands() -> None:
    """Not a drawn box: the shell sends the commands Core already had."""
    composable = COMPOSABLE.read_text(encoding="utf-8")
    assert "temporal.landmark.list" in composable
    assert "temporal.landmark.add" in composable
    assert "landmarks" in composable


async def test_what_is_recorded_is_what_was_said(tmp_path: Path) -> None:
    """The row keeps the sentence -- not a form of words around it."""
    from sora.store import apply_migrations, create_engine, dispose_engine

    eng = await create_engine(tmp_path / "landmark-surface.db")
    await apply_migrations(eng)
    try:
        store = TemporalRitualStore(eng)
        row = await store.record_landmark(label="第一次一起完成引导", kind="milestone")
        assert row["label"] == "第一次一起完成引导"
        listed = await store.list_landmarks()
        assert [item["label"] for item in listed] == ["第一次一起完成引导"]
    finally:
        await dispose_engine(eng)
