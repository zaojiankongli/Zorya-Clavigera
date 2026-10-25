"""「做完了」不能让目标从卡片上消失（P-178）。

`advance_goal` 在最后一步完成时写的是 `status = "done"`（Core 为老客户端保留这个词，见
`GOAL_DONE_STATUS` 的注释），而卡片的「最近做完」只读 `status = "completed"`。于是：
**她一件计划做完，
那条目标就从界面上消失了**——它既不在工作列表里（已终止），也不在「最近做完」里（那个词不匹配）。

这一片让壳**两个词都读**并合并。本文件钉住两件事：

- **壳**确实发了两个读（`completed` 与 `done`），且合并后的列表进 `goalsCompleted`；
- **Core** 确实能把 `done` 列出来（`list_goals(status="done")` 拿得到刚完成的目标）——否则壳多读一次
  只会永远拿到空数组，那是最糟的「看起来修了」。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sora.application.life import GOAL_DONE_STATUS, GoalLifeStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine

NOW = datetime(2026, 10, 25, 10, 0, tzinfo=UTC)


async def _store(tmp_path):
    engine = await create_engine(tmp_path / "goal-done.db")
    await apply_migrations(engine)
    return GoalLifeStore(engine, clock=FakeClock(NOW))


async def test_core_can_list_the_done_status(tmp_path) -> None:
    store = await _store(tmp_path)
    goal = await store.create_goal(title="一件事", steps=["只一步"], owner="user")
    await store.advance_goal(goal["goal_id"])
    row = await store.get_goal(goal["goal_id"])
    assert row is not None
    assert row["status"] == GOAL_DONE_STATUS, (
        "advance_goal writes its own terminal word; the shell has to know it"
    )
    listed = await store.list_goals(status=GOAL_DONE_STATUS)
    assert [g["goal_id"] for g in listed] == [goal["goal_id"]], (
        "the shell reads this list -- an empty answer here would be a silent no-op"
    )


def test_the_shell_reads_both_terminal_words_and_merges_them() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    store = (root / "shell" / "src" / "composables" / "useCompanion.ts").read_text(
        encoding="utf-8"
    )
    assert 'status: "completed"' in store
    assert 'status: "done"' in store, (
        "without this read a finished goal appears in no list at all"
    )
    merged = store[store.index("goalsCompleted.value = [") :]
    assert "completed.payload.goals" in merged[:200]
    assert "done.payload.goals" in merged[:300]