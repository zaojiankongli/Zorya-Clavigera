"""她心里话的界面：她自己的话，有地方可读，没话时不出声（P-33）。

Core 那半在 tests/test_inner_her_voice.py；这里钉的是壳：

- 卡片读的是 Core 的两份名单（她还没说的 / 她告诉你的），界面自己**不拥有**任何
  一条心事；
- 每条心事有两个动作：「告诉我」（分享）与「收回」（重新封上），别的按钮不发明；
- 她没话说的时候这张卡**不出现**（安静是正常态）；
- 界面上关于她的话仍然是她的语气，不出现系统口吻。

No Provider runs here.
"""

from __future__ import annotations

import pathlib

REPO = pathlib.Path(__file__).resolve().parents[1]
SHELL = REPO / "shell" / "src"
CARD = SHELL / "components" / "InnerThoughtsCard.vue"
APP = SHELL / "App.vue"
COMPOSABLE = SHELL / "composables" / "useCompanion.ts"


def _template(path: pathlib.Path) -> str:
    text = path.read_text(encoding="utf-8")
    start = text.find("<template>")
    end = text.find("</template>")
    assert start != -1 and end != -1, f"{path.name} has no template block"
    return text[start:end]


def test_the_card_reads_the_two_halves_from_core() -> None:
    composable = COMPOSABLE.read_text(encoding="utf-8")
    assert '"inner.list"' in composable
    assert '"inner.share"' in composable and '"inner.hide"' in composable
    assert "reply.payload.thoughts" in composable
    assert "reply.payload.shared" in composable
    assert "shareThought" in composable and "hideThought" in composable
    # The share has to know WHICH conversation to speak into: the gesture ends
    # with her line in the chat, not only in the card.
    assert "conversation_id: conversationId.value" in composable


def test_the_card_has_the_two_actions_and_no_others() -> None:
    card = CARD.read_text(encoding="utf-8")
    for needle in (
        'data-testid="inner-card"',
        'data-testid="inner-share"',
        'data-testid="inner-hide"',
        # What the card calls its contents must be true of them: these lines are
        # ones she said and marked as her own note, so "她自己记下的" is the
        # honest name and "还没说的" would overclaim.
        "她自己记下的",
        "她已经说过的",
        "读给我听",
        "收回",
    ):
        assert needle in card, needle
    for overclaim in ("她还没说的", "她告诉你的"):
        assert overclaim not in card, f"the card still claims {overclaim}"


def test_the_card_is_silent_when_she_has_nothing() -> None:
    """No thoughts, no card: a normal state needs no panel.

    P-60 added ONE clause: the card also shows when the person has CLOSED her
    private space -- otherwise the switch would be a one-way door (she could
    turn it off and never turn it on again).

    The other half of the sentence still holds: a read that FAILED leaves the
    space open (the flag's default is ON), so a failed read still conjures
    nothing.
    """
    shown = _template(CARD)
    assert 'v-if="thoughts.length || shared.length || !enabled"' in shown, (
        "a read that failed must not conjure the card into existence -- and a "
        "CLOSED private space must still show it, or the switch is a one-way door"
    )


def test_the_card_speaks_her_language() -> None:
    shown = _template(CARD)
    for word in ("闸门", "冷却", "每日预算", "偏高", "偏低", "Core 的", "候选"):
        assert word not in shown, f"the card still says {word}"


def test_the_card_says_when_something_can_no_longer_be_read() -> None:
    """A redacted thought must not render as an empty line.

    An empty line reads as "she has nothing to say"; the truth is "that one can
    no longer be read" (its sources are gone).
    """
    card = CARD.read_text(encoding="utf-8")
    assert "那句已经不能看了" in card
    assert "item.redacted" in card


def test_the_app_renders_the_card() -> None:
    app = APP.read_text(encoding="utf-8")
    assert "InnerThoughtsCard" in app
    assert ':thoughts="innerThoughts"' in app
    assert ':shared="sharedThoughts"' in app
