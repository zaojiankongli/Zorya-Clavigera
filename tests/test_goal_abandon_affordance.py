"""放弃一条目标，要写原因（P-62）。

goals-life §4 的状态机里，`abandoned` 一直都在，Core 也**早就**实现了它：
`set_goal_status(goal, "abandoned", reason=...)`——而且**没有原因就拒绝**（§4：「失败
和放弃有原因，不能为了叙事假装完成」），终态也**冻住**（§4 的图没有从终态出发的边）。

**缺的是壳那一半**：目标卡上只有「做完了」和「先放一放」，**没有「放弃」**——所以一个人
只能把一条目标放着（看着像还在做），或者干脆不理它。P-21 当年**刻意**没放这个按钮
（「不打算做，避免造产品语义」）；这一片补上它，因为要补的语义**Core 已经有了**：状态、
必需的原因、终态冻结、读面带着原因——壳只是把它们露出来。

本文件钉住：

- **Core**：放弃一条目标**必须带原因**（不带就拒绝）✓（这条本来就有，这一轮钉住它）；
- **Core**：读面把**原因带出来** ✓（不然界面上写「已放弃」却说不出为什么）；
- **壳**：卡片上**有**「放弃」与原因输入 ✓，而且**没有原因就不能提交** ✓；
- **壳**：放弃之后那条目标**还在**（带着原因）✓——一件有名字的事实不该被吞掉。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.life import GoalLifeStore
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]
CARD = REPO / "shell" / "src" / "components" / "GoalCard.vue"
COMPOSABLE = REPO / "shell" / "src" / "composables" / "useCompanion.ts"


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    eng = await create_engine(tmp_path / "abandon.db")
    await apply_migrations(eng)
    yield GoalLifeStore(eng)
    await dispose_engine(eng)


async def _active_goal(store: GoalLifeStore) -> str:
    goal = await store.create_goal(title="把阳台的花都换一遍", kind="project")
    return str(goal["goal_id"])


async def test_abandoning_a_goal_needs_a_reason(store: GoalLifeStore) -> None:
    """§4: a failure and an abandonment both carry one -- no reason, no write."""
    goal_id = await _active_goal(store)
    with pytest.raises(ValueError, match="requires a reason"):
        await store.set_goal_status(goal_id, "abandoned")
    with pytest.raises(ValueError, match="requires a reason"):
        await store.set_goal_status(goal_id, "abandoned", reason="   ")


async def test_the_reason_travels_with_the_goal(store: GoalLifeStore) -> None:
    """The read face must carry it, or the surface can only say 「已放弃」."""
    goal_id = await _active_goal(store)
    updated = await store.set_goal_status(
        goal_id, "abandoned", reason="花期过了，换盆太折腾"
    )
    assert updated is not None
    assert updated["status"] == "abandoned"
    assert updated["reason"] == "花期过了，换盆太折腾"
    assert (await store.get_goal(goal_id))["reason"] == "花期过了，换盆太折腾"


async def test_an_abandoned_goal_is_frozen(store: GoalLifeStore) -> None:
    """§4's diagram has no edge out of a terminal state."""
    goal_id = await _active_goal(store)
    await store.set_goal_status(goal_id, "abandoned", reason="换了个想法")
    with pytest.raises(ValueError, match="terminal"):
        await store.set_goal_status(goal_id, "completed")


def test_the_card_offers_the_abandon_with_a_reason() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="goal-abandon"' in card
    assert 'data-testid="goal-abandon-reason"' in card
    assert 'data-testid="goal-abandon-submit"' in card
    # The submit button is disabled without a reason: Core refuses it, so the
    # surface must not pretend the reason is optional.
    assert "busy || !abandonReason.trim()" in card


def test_the_abandoned_goal_stays_visible_with_its_reason() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="goal-abandoned"' in card
    assert "已放弃" in card
    assert "goal.reason" in card, "the reason must be shown, not just the status"
    composable = COMPOSABLE.read_text(encoding="utf-8")
    assert "goalsAbandoned" in composable
    assert 'status: "abandoned"' in composable
    assert "abandonGoal" in composable
