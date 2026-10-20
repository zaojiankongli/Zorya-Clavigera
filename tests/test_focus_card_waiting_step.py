"""那张卡上，她哪一步在等你回话（P-64）。

「她现在在忙这些」是用户**第一眼**看的那张卡。它列着她在忙的目标、她项目的下一步、她还想
知道的事、她没写完的东西。

缺的是一件**用户能动手**的事：一个下一步如果**卡在用户身上**（goals-life §10：「需要用户选择
时进入 waiting，不替用户决定」），那行字和别的下一步长得一模一样——用户不知道**哪一条是
该他回话的**。

这一片把 Core 自己的 `waiting_on` 露出来：等用户的那一步，标签写「等你回话」；其余的仍
然写「下一步」。

本文件钉住（壳侧；`waiting_on` 是 Core 的事实 ✓，这一片不改 Core）：

- 那张卡**带上** `waiting_on` ✓（不带就无从判断 ✓）；
- 等用户的那一步标签是「等你回话」，其余仍是「下一步」 ✓；
- 标签是**状态**，不是对她说的话 ✓（它说的是「这一步在等你」，不是「她在等你」）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CARD = REPO / "shell" / "src" / "components" / "HerFocusCard.vue"
COMPOSABLE = REPO / "shell" / "src" / "composables" / "useCompanion.ts"


def test_the_card_knows_who_a_step_waits_for() -> None:
    """Without the waiting state the glance card cannot say whose move it is."""
    composable = COMPOSABLE.read_text(encoding="utf-8")
    assert "waiting_on" in composable, (
        "the next steps must carry Core's waiting_on -- otherwise the card "
        "cannot tell an actionable step from a moving one"
    )


def test_a_step_waiting_on_the_person_says_so() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert "等你回话" in card, "the step that waits on the person must say so"
    assert "下一步" in card, "the other steps keep their own label"
    assert 'step.waiting_on === "user"' in card, (
        "only a step waiting on the USER is the person's to answer (Core's own "
        "waiting_on)"
    )


def test_the_label_is_about_the_step_not_about_her() -> None:
    """It is a fact about the step, not a claim about her."""
    card = CARD.read_text(encoding="utf-8")
    assert "她在等你" not in card, (
        "the card must not put words in her mouth: what waits is the STEP, not she"
    )
