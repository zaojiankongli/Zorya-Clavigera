"""「已放弃」也要有日期、也要说清截断（P-181）。

P-180 给「最近做完」加了日期与三条上限，而**同一张卡片上**的「已放弃」还是老样子：
所有标题连成一片、没有日期、没有上限。

- **没有日期**：一条「为什么放弃」的记录，读者最想知道的是**什么时候**放弃的——
  理由离开了时间就成了传说；
- **没有上限**：放弃的事只会累积，那一行会越来越长。

这一片给同样的两件事：每条跟 `（MM-DD）`（同样从 `updated_at` 切）、只显三条 + 「等 N 件」、
整份列表进 `title`。理由照旧跟着标题走——**理由不可见等于没给理由**这条不变。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "shell" / "src" / "components" / "GoalCard.vue"


def test_the_abandoned_line_uses_the_same_cap_and_date() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert (
        "const abandonedShown = computed(() => (props.abandoned ?? []).slice(0, "
        "COMPLETED_SHOWN));"
    ) in card
    assert "(props.abandoned?.length ?? 0) - COMPLETED_SHOWN" in card
    assert "等 {{ abandonedMore }} 件" in card
    assert 'class="goal-done-day">{{ doneDay(goal) }}' in card


def test_the_reason_still_travels_with_each_row() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert '<span v-if="goal.reason"> —— {{ goal.reason }}</span>' in card


def test_the_full_list_stays_reachable() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert ':title="abandonedTitle"' in card


def test_the_testid_survives() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="goal-abandoned"' in card