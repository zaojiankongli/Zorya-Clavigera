"""「算完成的条件」在采纳之后仍然看得见（P-140）。

目标可以被标成「做完了」✓，可「做完」要有判据 ✓——那正是 `success_criteria` ✓。
它在**提议卡**上写着 ✓（P-62 起 ✓），但**采纳之后**从界面上消失 ✗：
偏偏在一个人准备判断「这件事算不算做完了」的那一刻，判据不见了 ✗。

这一片只把同一句话放回**在办目标**那一行 ✓（`data-testid="goal-criterion"` ✓），
没有新增字段、没有改 IPC ✓（`goal.list` 早就带着 `success_criteria` ✓）。

本文件钉住：

- 在办目标行渲染 `goal.success_criteria` ✓；
- 真浏览器旅程在**采纳之后**断言它还在 ✓（不是只断言提议卡 ✓）。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "shell" / "src" / "components" / "GoalCard.vue"
JOURNEY = ROOT / "shell" / "e2e" / "goal.e2e.mjs"


def test_the_active_goal_row_shows_its_criterion() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="goal-criterion"' in card
    assert "{{ goal.success_criteria }}" in card
    # The proposal branch already had its own criterion line; this one is keyed to
    # the active goal object, not to the proposal.
    assert "goal.success_criteria" in card


def test_the_journey_asserts_it_after_acceptance() -> None:
    journey = JOURNEY.read_text(encoding="utf-8")
    accepted = journey.split("采纳 accepts the proposal", 1)[0]
    tail = accepted.rsplit("const activeText", 1)[-1]
    assert "算完成的条件" in tail, (
        "the journey no longer checks the criterion on the ACTIVE goal -- a card"
        " that only shows it before 采纳 would pass the old assertion"
    )