"""目标卡片要说得出「走到第几步」（P-176）。

路线图一直记着一条缺口：**`goal_progress` / `goal_completed` 不可判定**——
卡片只知道「在推进 / 已放一放」，
说不出「这四步走到第几步」。而这份数据一直都在 `goal_steps` 里，只是没有任何读面交出**两个数字**。

这一片给 `get_goal` 与 `list_goals` 各加 `steps_done` / `steps_total`
（**从同一批行算出来**，所以两数不可能
互相矛盾），卡片在「有计划的」目标上显示「第 N/M 步」。

三条纪律写在实现里：

- **没有计划的目标报 0/0**（`steps_total = 0`），卡片**不显示**——「没有计划」不是「0/0 完成」；
- 两个数字来自**同一次读**（`get_goal` 用已载入的 steps；`list_goals` 用一条分组 COUNT），
  不存在「读到一半变了」的中间态；
- 不引入新事件、不新增迁移：`goal.state` 已经会在推进后推给壳。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sora.application.life import GoalLifeStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine

NOW = datetime(2026, 10, 25, 9, 0, tzinfo=UTC)


async def _store(tmp_path):
    engine = await create_engine(tmp_path / "goal-progress.db")
    await apply_migrations(engine)
    return GoalLifeStore(engine, clock=FakeClock(NOW))


async def test_the_counts_follow_the_plan(tmp_path) -> None:
    store = await _store(tmp_path)
    goal = await store.create_goal(
        title="写完一章",
        steps=["列出大纲", "写第一段", "改一遍"],
        owner="user",
    )
    row = await store.get_goal(goal["goal_id"])
    assert row is not None
    assert (row["steps_done"], row["steps_total"]) == (0, 3)
    await store.advance_goal(goal["goal_id"])
    row = await store.get_goal(goal["goal_id"])
    assert (row["steps_done"], row["steps_total"]) == (1, 3)
    listed = await store.list_goals(status=None)
    same = next(g for g in listed if g["goal_id"] == goal["goal_id"])
    assert (same["steps_done"], same["steps_total"]) == (1, 3), (
        "the list face must report the same numbers as the single read"
    )


async def test_a_goal_without_a_plan_reports_zero_of_zero(tmp_path) -> None:
    store = await _store(tmp_path)
    goal = await store.create_goal(title="先想想", steps=None, owner="user")
    row = await store.get_goal(goal["goal_id"])
    assert (row["steps_done"], row["steps_total"]) == (0, 0)
    listed = await store.list_goals(status=None)
    same = next(g for g in listed if g["goal_id"] == goal["goal_id"])
    assert (same["steps_done"], same["steps_total"]) == (0, 0)


async def test_all_steps_done_is_a_finished_plan(tmp_path) -> None:
    store = await _store(tmp_path)
    goal = await store.create_goal(title="两步的事", steps=["一", "二"], owner="user")
    await store.advance_goal(goal["goal_id"])
    await store.advance_goal(goal["goal_id"])
    row = await store.get_goal(goal["goal_id"])
    assert (row["steps_done"], row["steps_total"]) == (2, 2)
    assert row["status"] == "done"


def test_the_card_shows_the_count_only_when_there_is_a_plan() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    card = (root / "shell" / "src" / "components" / "GoalCard.vue").read_text(
        encoding="utf-8"
    )
    assert 'data-testid="goal-progress"' in card
    assert "第 {{ goal.steps_done ?? 0 }}/{{ goal.steps_total }} 步" in card
    assert 'v-if="(goal.steps_total ?? 0) > 0"' in card, (
        "a goal with no plan must render nothing, not 0/0"
    )