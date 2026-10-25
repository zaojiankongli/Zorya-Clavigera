"""「做完了」可以点开看记录（P-199）。

做完的目标现在留在卡片上（P-178）、有日期（P-180）、会被截断并说明（P-182），但**它仍然只是一行字**：

读的人看不到「它是什么时候做完的」「当初算完成的条件是什么」——而这条记录恰恰是判断「这次算不算做完」的依据。

这一片把每条做完的标题变成可点的一行，点开显示：**做完于（日期）**、**当时的条件**（或明说当时没有写下条件）。

同时钉住一个脆的地方：那个展开块里也有 `.goal-done-day` 这样的元素，
**留着不关会让后面数日期的断言读错**——
旅程在本片第一次跑就撞上了（`5 !== 3`），所以在这一步结束前**必须把它关掉**。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "shell" / "src" / "components" / "GoalCard.vue"
JOURNEY = ROOT / "shell" / "e2e" / "goal.e2e.mjs"


def test_a_finished_goal_can_be_opened() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="goal-done-open"' in card
    assert 'data-testid="goal-done-record"' in card
    assert "function toggleDone(" in card


def test_the_record_says_when_and_against_what() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert "做完于 {{ doneDay(goal) }}" in card
    assert 'data-testid="goal-done-criterion"' in card
    assert "当时没有写下完成的条件。" in card, (
        "an absent criterion is a fact to state, not a row to omit"
    )


def test_the_journey_closes_the_record_again() -> None:
    journey = JOURNEY.read_text(encoding="utf-8")
    assert 'getByTestId("goal-done-open").first().click()' in journey
    assert 'getByTestId("goal-done-record").waitFor({ state: "detached"' in journey, (
        "the record must be closed before the step that counts dated rows"
    )