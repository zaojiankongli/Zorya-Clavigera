"""「最近做完」要有日期，也要说清截断了（P-180）。

P-178 把做完的目标留在了卡片上，但那一行是**所有标题用「、」连起来**，且**没有日期**：

- 「最近做完」没有日期 = 「最近」不可读（要人自己记）；
- 做完的事越积越多，这一行会无限长。

这一片给：

- **日期**：`（MM-DD）`，从 Core 每行都带的 `updated_at` 直接切出来（不引日期库，也避免用
  `Date()` 做本地时区换算而偏移一天）；
- **只说三条**：最新的三条 + 「等 N 件」，整份列表放进 `title`（悬停可看全）；
- 其余照旧：`goal-completed` 这个 testid 不变，所以既有旅程的定位不受影响。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "shell" / "src" / "components" / "GoalCard.vue"
STORE = ROOT / "shell" / "src" / "composables" / "useCompanion.ts"


def test_the_row_type_carries_the_stamp_core_sends() -> None:
    store = STORE.read_text(encoding="utf-8")
    assert "updated_at?: string;" in store


def test_the_line_shows_a_day_per_goal() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert "function doneDay(" in card
    assert "stamp.slice(5, 10)" in card, (
        "the day comes from Core own stamp; no Date() conversion, which could"
        " shift by a timezone",
    )
    assert "goal-done-day" in card


def test_only_three_are_shown_and_the_rest_is_counted() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert "const COMPLETED_SHOWN = 3;" in card
    assert "slice(0, COMPLETED_SHOWN)" in card
    assert "(props.completed?.length ?? 0) - COMPLETED_SHOWN" in card
    assert "等 {{ completedMore }} 件" in card
    assert ":title=" in card, "the full list must stay reachable"


def test_the_testid_survives_so_journeys_keep_their_hook() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="goal-completed"' in card