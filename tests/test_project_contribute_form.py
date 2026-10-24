"""共同项目里，你也能提一个取舍／问一个问题（P-67）。

shared-culture §6（创作陪伴）：「**双方轮流贡献**」；§9 的 API 里也有 `propose_culture_item`/
`create_creative_branch` 那一类「由人提、由另一边接」的入口。

面板上那条「走到这一步的经过」（P-58 ✓）列着取舍、未决问题与分歧——但**上面**一直只有
另一边能写：Core 的生命周期会写它们，**人写不了**。所以「轮流」这件事实际上只有一轮 ✓。

这一片补上人的那一轮：

- 面板上多一段「记一条」✓：一个取舍（要定哪件事 + 定了哪一个）或一个问题 ✓；
- 写进去的行带 `actor="user"` ✓ —— 是**你**定的，不是她定的 ✓；
- 空的取舍**不能提交** ✓（Core 本来就会拒 ✓，界面不该假装它是可选的 ✓）。

本文件钉住（壳侧；两个 IPC 早就在 ✓，只是没人从界面发过 ✓）：

- 取舍走 `project.decision.add` ✓、问题走 `project.question.add` ✓；
- 两条都带 `actor: "user"` ✓；
- 提交按钮在没有内容时是**关掉**的 ✓。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PANEL = REPO / "shell" / "src" / "components" / "ProjectPanel.vue"


def test_the_panel_offers_a_turn_in_the_reasoning() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    for needle in (
        'data-testid="project-contribute"',
        'data-testid="contribute-kind"',
        'data-testid="contribute-question"',
        'data-testid="contribute-option"',
        'data-testid="contribute-submit"',
    ):
        assert needle in panel, needle


def test_both_kinds_reach_core_as_the_person() -> None:
    """The turn is YOURS: the rows say who decided."""
    panel = PANEL.read_text(encoding="utf-8")
    assert '"project.decision.add"' in panel
    assert '"project.question.add"' in panel
    # P-150 added a third turn (a disagreement) and a settle action, so the count
    # moved from 2 to 4. The check is still "every write names the person as the
    # actor" -- it just counts one more turn and the settle call.
    assert '"project.disagree.add"' in panel
    assert '"project.disagree.settle"' in panel
    assert panel.count('actor: "user"') == 4, (
        "every contribution is written by the person -- the trail says who decided"
    )


def test_an_empty_turn_cannot_be_sent() -> None:
    """Core refuses an empty decision; the surface must not pretend otherwise."""
    panel = PANEL.read_text(encoding="utf-8")
    assert "!contributeQuestion.trim()" in panel
    # P-150: a disagreement also needs its position (Core refuses an empty one),
    # so the guard is now "anything but a question needs the second field".
    assert "contributeKind !== 'question' && !contributeOption.trim()" in panel
